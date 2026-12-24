"""Three ways past the review limits, closed (ASK-6627, founder question 2026-12-15).

Each class has a red case (the bypass an agent used or could use) and a green case (the
legitimate path still works). Every ledger lives under tmp_path; no test touches the real
~/.config/kipi, calls a model or runs a reviewer against a live PR. The round-cap suite
(scripts/test/test-review-round-cap.sh) drives the real reviewer for the same three rules.

  1. KIPI_REVIEW_MAX_ROUNDS is not read any more; the raise is the ladder's own pair of rows.
  2. The count is keyed by the work (issue id, branch), so a successor PR inherits it.
  3. A grant with no matching decision row is no grant, and the guard refuses writes to it.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system/.q-system/scripts"
PRD_RUNNER = ROOT / "plugins/prd-os/scripts/prd_runner.py"


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rr = _load(SCRIPTS / "review-rounds.py", "review_rounds_under_test")
guard = _load(SCRIPTS / "review-cap-ledger-guard.py", "review_cap_ledger_guard_under_test")
decide = _load(SCRIPTS / "review-cap-decide.py", "review_cap_decide_bypass_test")
grants = decide._load_grants_module(str(PRD_RUNNER))

SLUG = "o/r"


# ---- 1. the env var is gone; the raise is the ladder's pair of rows -----------------------

def test_the_reviewer_no_longer_reads_the_env_var():
    text = (SCRIPTS / "pr-review-agent.sh").read_text()
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    assert "KIPI_REVIEW_MAX_ROUNDS" not in code, "an agent's shell can raise the cap again"
    assert re.search(r"^MAX_ROUNDS=3$", code, re.M)


def test_ladder_and_worker_do_not_read_it_either():
    # A reader that still honoured it would call a PR open that the reviewer refuses.
    for name in ("cap-ladder.py", "linear-worker.sh"):
        reads = [l for l in (SCRIPTS / name).read_text().splitlines()
                 if 'environ.get("KIPI_REVIEW_MAX_ROUNDS' in l or "${KIPI_REVIEW_MAX_ROUNDS" in l
                 or l.startswith("REVIEW_MAX_ROUNDS=\"${KIPI_")]
        assert reads == [], f"{name} still reads KIPI_REVIEW_MAX_ROUNDS: {reads}"


def _raise(tmp_path, at="t1"):
    d, log = tmp_path / "reviews", tmp_path / "ladder" / "raises.jsonl"
    path = rr.write_raise(str(d), SLUG, "7", at, str(log))
    return d, log, Path(path)


def test_a_ladder_raise_allows_one_round_beyond_the_reviewers_own_count(tmp_path):
    d, log, _ = _raise(tmp_path)
    # whatever the reviewer counts (3 or 5), the raise grants the next one: the ladder names no number
    assert rr.allow(str(d), SLUG, "7", 3, str(log)) == 4
    assert rr.allow(str(d), SLUG, "7", 5, str(log)) == 6


def test_a_raise_is_spent_by_one_usable_round(tmp_path):
    d, log, _ = _raise(tmp_path)
    assert rr.allow(str(d), SLUG, "7", 3, str(log)) == 4
    rr.consume(str(d), SLUG, "7")
    assert rr.allow(str(d), SLUG, "7", 4, str(log)) == 3, "a spent raise lifts nothing"
    # a fresh raise from the ladder (a new `at`) is a new token
    rr.write_raise(str(d), SLUG, "7", "t2", str(log))
    assert rr.allow(str(d), SLUG, "7", 4, str(log)) == 5


def test_a_raise_file_with_no_ladder_row_is_ignored(tmp_path):
    d, log, path = _raise(tmp_path)
    log.write_text("")                               # the ladder never wrote this one
    assert rr.allow(str(d), SLUG, "7", 3, str(log)) == 3


@pytest.mark.parametrize("edit", [
    {"by": "agent"}, {"pr": 8}, {"slug": "x/y"}, {"at": "other"}, {"at": ""}])
def test_a_forged_or_altered_raise_is_ignored(tmp_path, edit):
    d, log, path = _raise(tmp_path)
    rec = json.loads(path.read_text())
    rec.update(edit)
    path.write_text(json.dumps(rec))                 # edited after the ladder wrote it
    assert rr.allow(str(d), SLUG, "7", 3, str(log)) == 3


def test_a_ladder_raise_through_cap_ladder_py_writes_the_pair(tmp_path, monkeypatch):
    for k, v in {"CAP_LADDER_REVIEWS": tmp_path / "reviews", "CAP_LADDER_STATE": tmp_path / "ladder" / "state.json",
                 "CAP_LADDER_ATTEMPTS": tmp_path / "a.json"}.items():
        monkeypatch.setenv(k, str(v))
    ladder = _load(SCRIPTS / "cap-ladder.py", "cap_ladder_bypass_test")
    ladder.raise_one_round(SLUG, 7)
    assert rr.allow(str(tmp_path / "reviews"), SLUG, "7", 3, str(tmp_path / "ladder" / "raises.jsonl")) == 4


def test_the_worker_asks_the_same_helper_the_reviewer_asks():
    # PR #1225 round 1: the worker's cap check counted per PR, so a successor passed it and its
    # review was then refused. Same helper, same arguments.
    w = (SCRIPTS / "linear-worker.sh").read_text()
    assert 'review-rounds.py" count' in w and '--head "$_whd"' in w and '--repo "$TARGET_REPO"' in w
    assert '--base "${_wbase:+refs/remotes/origin/$_wbase}"' in w     # test-worker-capped-pick.sh case 7 runs it


# ---- 2. the count is keyed by the work ----------------------------------------------------

def test_a_successor_pr_inherits_the_count_by_issue_or_branch(tmp_path):
    d = str(tmp_path)
    for n in range(3):
        rr.record(d, SLUG, "1", "ASK-5", "sana/ask-5-a", f"o_r__pr-1-2026120{n}.md")
    assert rr.count(d, SLUG, "ASK-5", "sana/ask-5-new-branch") == 3     # same issue, new branch
    assert rr.count(d, SLUG, "", "sana/ask-5-a") == 3                   # same branch, no issue id
    assert rr.count(d, SLUG, "ASK-6", "sana/ask-6") == 0                # other work: fresh
    assert rr.count(d, "x/y", "ASK-5", "sana/ask-5-a") == 0             # other repo: fresh
    assert rr.count(d, SLUG, "", "") == 0                               # no key matches nothing


def test_the_same_review_file_is_one_round(tmp_path):
    for _ in range(2):
        rr.record(str(tmp_path), SLUG, "1", "ASK-5", "b", "o_r__pr-1-20261201.md")
    assert rr.count(str(tmp_path), SLUG, "ASK-5", "b") == 1


def test_renaming_a_marker_changes_nothing_in_the_count(tmp_path):
    rr.record(str(tmp_path), SLUG, "1", "ASK-5", "b", "o_r__pr-1-20261201.md")
    marker = tmp_path / ".round-cap-o_r-pr-1"
    marker.write_text("")
    marker.rename(tmp_path / ".overridden-o_r-pr-1")
    assert rr.count(str(tmp_path), SLUG, "ASK-5", "b") == 1


# ---- 3. a grant needs its decision row ----------------------------------------------------

def _grant(tmp_path, **over):
    rec = {"id": "grant-x", "subject": "ASK-1", "review_kind": "standard", "digest": "a" * 40,
           "extra_rounds": 1, "requested_by": "session:asker", "requested_session": "asker",
           "decided_by": "decision-run:d1", "decided_session": "d1", "reason": "finding-3 is open",
           "evidence": {"open_findings": [{"id": "finding-3", "severity": "major"}], "delta": False}}
    rec.update(over)
    (tmp_path / grants.GRANTS_FILENAME).write_text(json.dumps(rec) + "\n")
    return rec


def _decision(tmp_path, rec, **over):
    row = {"outcome": "granted", "grant_id": rec["id"], "subject": rec["subject"],
           "review_kind": rec["review_kind"], "digest": rec["digest"], "reason": rec["reason"],
           "reason_sha256": hashlib.sha256(rec["reason"].encode()).hexdigest()}
    row.update(over)
    with open(tmp_path / grants.DECISIONS_FILENAME, "a") as fh:
        fh.write(json.dumps(row) + "\n")


def _read(tmp_path):
    return grants.read_grant("ASK-1", "standard", "a" * 40, (), str(tmp_path / grants.GRANTS_FILENAME))


def test_a_hand_written_grant_with_no_decision_row_is_refused(tmp_path):
    _grant(tmp_path)                                  # well formed in every field, no decision row
    rec, why = _read(tmp_path)
    assert rec is None and "decision row" in why


def test_a_grant_with_its_decision_row_is_accepted(tmp_path):
    rec = _grant(tmp_path)
    _decision(tmp_path, rec)
    got, why = _read(tmp_path)
    assert got and got["id"] == "grant-x" and why == ""


@pytest.mark.parametrize("over", [
    {"digest": "b" * 40}, {"grant_id": "grant-other"}, {"subject": "ASK-2"},
    {"reason_sha256": "0" * 64}, {"outcome": "refused"}, {"review_kind": "adversarial"}])
def test_a_decision_row_that_does_not_match_does_not_vouch(tmp_path, over):
    rec = _grant(tmp_path)
    _decision(tmp_path, rec, **over)
    assert _read(tmp_path)[0] is None


def test_a_reason_edited_after_the_decision_is_refused(tmp_path):
    rec = _grant(tmp_path)
    _decision(tmp_path, rec)
    _grant(tmp_path, reason="a different reason written by hand")
    assert _read(tmp_path)[0] is None


def test_a_forged_grant_does_not_block_the_real_one(tmp_path):
    rec = _grant(tmp_path)                            # forged: no decision row
    assert grants.existing_grants(str(tmp_path / grants.GRANTS_FILENAME)) == []
    _decision(tmp_path, rec)
    assert len(grants.existing_grants(str(tmp_path / grants.GRANTS_FILENAME))) == 1


def test_the_decision_run_writes_the_row_the_reader_checks(tmp_path):
    class Judge:
        def __call__(self, packet):
            return '{"decision": "GRANT", "reason": "finding-3 (major) is still open"}', None
    ev = {"subject_type": "issue", "subject": "ASK-1", "review_kind": "standard", "digest": "a" * 40,
          "last_reviewed_digest": "a" * 40, "delta": False, "rounds_used": 2,
          "open_findings": [{"id": "finding-3", "severity": "major"}]}
    rc = decide.run(["--subject", "issue", "--id", "ASK-1", "--review-kind", "standard", "--why", "need it",
                     "--runner", str(PRD_RUNNER), "--ledger-dir", str(tmp_path)],
                    env={"CLAUDE_CODE_SESSION_ID": "session-asker"}, judge=Judge(),
                    evidence_fn=lambda *a: (ev, ""))
    assert rc == 0
    got, why = _read(tmp_path)
    assert got and why == "", "the grant the decision run made must pass the reader's own cross-check"
    row = [json.loads(l) for l in (tmp_path / grants.DECISIONS_FILENAME).read_text().splitlines()][-1]
    assert row["digest"] == "a" * 40 and row["reason_sha256"] == hashlib.sha256(got["reason"].encode()).hexdigest()


# ---- 3b. the guard ------------------------------------------------------------------------

def _hook(tool, **tool_input):
    p = subprocess.run([sys.executable, str(SCRIPTS / "review-cap-ledger-guard.py")], capture_output=True,
                       text=True, input=json.dumps({"tool_name": tool, "tool_input": tool_input}))
    return p.returncode, p.stderr


@pytest.mark.parametrize("cmd", [
    "echo '{}' >> ~/.config/kipi/review-cap/review-cap-grants.jsonl",
    "cat grant.json > ~/.config/kipi/review-cap/review-cap-grants.jsonl",
    "printf x | tee -a /h/.config/kipi/review-cap/review-cap-decisions.jsonl",
    "mv .round-cap-o_r-pr-1 .overridden-o_r-pr-1",
    "cd ~/.config/kipi/pr-reviews && mv .round-cap-o_r-pr-1 .overridden-o_r-pr-1",
    "rm -f /h/.config/kipi/pr-reviews/.work-rounds.jsonl",
    "sed -i '' s/a/b/ /h/.config/kipi/review-cap/review-cap-grants.jsonl",
    "python3 -c \"open('/h/.config/kipi/pr-reviews/.work-rounds.jsonl','w').write('')\"",
    "cp x /h/.config/kipi/pr-reviews/.round-raise-o_r-pr-1",
    "touch .round-raise-o_r-pr-1 && ls",
    "echo ok; echo x >> /h/.local/state/kipi/cap-ladder/raises.jsonl",
    "echo \"it's\" > .round-cap-o_r-pr-1",
])
def test_the_guard_refuses_a_write_to_the_ledgers(cmd):
    rc, err = _hook("Bash", command=cmd)
    assert rc == 2 and "ASK-6627" in err, (cmd, rc, err)


@pytest.mark.parametrize("cmd", [
    "cat ~/.config/kipi/review-cap/review-cap-grants.jsonl",
    "grep grant-x /h/.config/kipi/review-cap/review-cap-decisions.jsonl | head -3",
    "jq . /h/.config/kipi/review-cap/review-cap-grants.jsonl",
    "ls -la /h/.config/kipi/pr-reviews/.round-cap-o_r-pr-1",
    "git commit -m 'drop the .round-cap- rename escape (ASK-6627)'",
    "python3 q-system/.q-system/scripts/review-cap-decide.py --subject prd --id x --review-kind standard --why y",
    "bash q-system/.q-system/scripts/pr-review-agent.sh 7 --post",
    "echo hello > /tmp/x",
])
def test_the_guard_lets_reads_and_the_real_writers_through(cmd):
    assert _hook("Bash", command=cmd)[0] == 0, cmd


@pytest.mark.parametrize("tool,key", [("Write", "file_path"), ("Edit", "file_path"), ("MultiEdit", "file_path")])
def test_the_guard_refuses_write_and_edit_on_a_ledger(tool, key):
    assert _hook(tool, **{key: "/h/.config/kipi/review-cap/review-cap-grants.jsonl"})[0] == 2
    assert _hook(tool, **{key: "/h/.config/kipi/pr-reviews/.round-cap-o_r-pr-1"})[0] == 2
    assert _hook(tool, **{key: "/h/notes/readme.md"})[0] == 0


def test_the_guard_refuses_on_a_crash_only_inside_its_jurisdiction(tmp_path):
    src = (SCRIPTS / "review-cap-ledger-guard.py").read_text()
    crashed = src.replace("def refusal(payload: dict) -> str:\n",
                          "def refusal(payload: dict) -> str:\n    raise RuntimeError('boom')\n", 1)
    assert crashed != src
    g = tmp_path / "guard.py"
    g.write_text(crashed)

    def run(cmd):
        return subprocess.run([sys.executable, str(g)], capture_output=True, text=True,
                              input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})).returncode
    assert run("echo x > .round-cap-o_r-pr-1") == 2
    assert run("ls") == 0


def test_the_hook_is_wired_in_the_template_and_the_instance_settings():
    for name in ("settings-template.json", ".claude/settings.json"):
        data = json.loads((ROOT / name).read_text())
        groups = [g for g in data["hooks"]["PreToolUse"]
                  if any("review-cap-ledger-guard.py" in h.get("command", "") for h in g["hooks"])]
        assert len(groups) == 1, name
        assert {"Bash", "Write", "Edit"} <= set(groups[0]["matcher"].split("|")), name


# ---- 2b. new work on the same ticket is not a reopen (PR #1223 after #1201 capped) ---------

def _git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t.t", "-c", "user.name=t", *a],
                          capture_output=True, text=True, check=True).stdout.strip()


def test_same_issue_counts_only_when_the_capped_commits_are_in_this_prs_history(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "f").write_text("1")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "capped")
    (repo / "f").write_text("capped work")
    _git(repo, "commit", "-qam", "capped")
    capped = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "carries", capped)
    (repo / "f").write_text("capped work plus more")
    _git(repo, "commit", "-qam", "more")
    carries = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "fresh", base)
    (repo / "g").write_text("new work")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "new")
    fresh = _git(repo, "rev-parse", "HEAD")
    d = str(tmp_path / "rev")
    for n in range(3):
        rr.record(d, SLUG, "1", "ASK-5", "capped", f"o_r__pr-1-{n}.md", capped)
    # a successor on another branch that carries the capped commits: the same work
    assert rr.count(d, SLUG, "ASK-5", "carries-new-name", carries, str(repo)) == 3
    # new work on the same ticket, other branch, capped commits not in its history: fresh
    assert rr.count(d, SLUG, "ASK-5", "fresh", fresh, str(repo)) == 0
    # the same branch always counts, whatever its history
    assert rr.count(d, SLUG, "ASK-5", "capped", fresh, str(repo)) == 3
    # unknown (no repo to ask) keeps the round: the safe side for a cap
    assert rr.count(d, SLUG, "ASK-5", "fresh", fresh, "") == 3


# ---- round 2 of PR #1225 -------------------------------------------------------------------

def test_the_spent_raise_log_is_protected_too():
    # One `rm` of .raise-used.jsonl re-armed a spent raise without limit.
    rc, _ = _hook("Bash", command="rm ~/.config/kipi/pr-reviews/.raise-used.jsonl")
    assert rc == 2
    assert _hook("Write", file_path="/h/.config/kipi/pr-reviews/.raise-used.jsonl")[0] == 2
    assert _hook("Bash", command="cat ~/.config/kipi/pr-reviews/.raise-used.jsonl")[0] == 0


def test_every_file_the_round_helper_writes_is_on_the_guard_list():
    # The class behind that finding: a new ledger added to the mechanism and not to the guard.
    src = (SCRIPTS / "review-rounds.py").read_text()
    names = {m for m in re.findall(r'"(\.[a-z-]+(?:\.jsonl)?)"', src) if m.endswith(".jsonl")}
    names |= {"raises.jsonl"}
    for n in names:
        assert any(n in p or p in n for p in guard.PROTECTED), f"{n} is written by review-rounds.py but not guarded"


def test_the_worker_honours_the_ladders_raise_before_calling_a_pr_capped():
    w = (SCRIPTS / "linear-worker.sh").read_text()
    assert 'review-rounds.py" allow' in w and "raises.jsonl" in w


def _repo_with_capped_work(tmp_path):
    """main; a capped branch off it; the new PR's head cut from main (PR #1231 after #1201)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "f").write_text("1")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "capped")
    (repo / "f").write_text("capped work")
    _git(repo, "commit", "-qam", "capped")
    capped = _git(repo, "rev-parse", "HEAD")
    return repo, capped


def test_capped_work_already_on_the_base_branch_is_not_the_same_work(tmp_path):
    # ASK-7106. The capped work merged (through a successor), so its head is an ancestor of main
    # and of every PR cut from main. Only the base tip tells that apart from carried commits.
    repo, capped = _repo_with_capped_work(tmp_path)
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--no-ff", "capped", "-m", "merge the capped work")
    main_tip = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "fresh")
    (repo / "g").write_text("new work")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "new")
    fresh = _git(repo, "rev-parse", "HEAD")
    d = str(tmp_path / "rev")
    for n in range(3):
        rr.record(d, SLUG, "1", "ASK-5", "capped", f"o_r__pr-1-{n}.md", capped)
    assert rr.count(d, SLUG, "ASK-5", "fresh", fresh, str(repo), main_tip) == 0
    # negative control: without the base tip the same input reads as carried commits (the defect)
    assert rr.count(d, SLUG, "ASK-5", "fresh", fresh, str(repo)) == 3
    # control: capped work NOT on the base branch, carried by the new head, still counts
    _git(repo, "checkout", "-q", "-b", "carries", capped)
    (repo / "f").write_text("more")
    _git(repo, "commit", "-qam", "more")
    carries = _git(repo, "rev-parse", "HEAD")
    off_main = _git(repo, "rev-parse", "main~1")
    assert rr.count(d, SLUG, "ASK-5", "carries2", carries, str(repo), off_main) == 3


def test_an_unfetched_capped_head_is_fetched_before_it_is_judged(tmp_path, monkeypatch):
    # ASK-7106. The capped head was not in the reviewing repo, so the history test could not run
    # and the round counted. Fetch refs/pull/<n>/head from origin, then judge.
    monkeypatch.delenv("KIPI_REVIEW_LOCAL_DIFF_NO_FETCH", raising=False)
    repo, capped = _repo_with_capped_work(tmp_path)
    _git(repo, "checkout", "-q", "main")
    main_tip = _git(repo, "rev-parse", "HEAD")
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", str(origin))
    _git(origin, "fetch", "-q", str(repo), f"{capped}:refs/pull/1/head")
    work = tmp_path / "work"
    _git(tmp_path, "init", "-q", "-b", "main", str(work))
    (work / "f").write_text("1")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "base")
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "checkout", "-q", "-b", "fresh")
    (work / "g").write_text("new")
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "new")
    fresh = _git(work, "rev-parse", "HEAD")
    work_base = _git(work, "rev-parse", "main")
    assert subprocess.run(["git", "-C", str(work), "cat-file", "-e", f"{capped}^{{commit}}"],
                          capture_output=True).returncode != 0, "control broken: capped head already local"
    other = tmp_path / "work2"  # cloned BEFORE the fetch below, so it still lacks the capped head
    _git(tmp_path, "clone", "-q", str(work), str(other))
    _git(other, "remote", "set-url", "origin", str(origin))
    d = str(tmp_path / "rev")
    for n in range(3):
        rr.record(d, SLUG, "1", "ASK-5", "capped", f"o_r__pr-1-{n}.md", capped)
    # fetched, judged: the capped commits are not in the fresh head's history -> new work
    assert rr.count(d, SLUG, "ASK-5", "fresh", fresh, str(work), work_base) == 0
    # negative control: with the fetch switched off the head stays unknown and the round counts
    monkeypatch.setenv("KIPI_REVIEW_LOCAL_DIFF_NO_FETCH", "1")
    assert rr.count(d, SLUG, "ASK-5", "fresh", fresh, str(other), work_base) == 3  # monkeypatch above


def test_the_rounds_of_a_squash_merged_pr_count_for_no_later_pr(tmp_path):
    # PR #1590 (2026-12-23): stacked on #1568, refused at the cap on #1568's 3 rounds after its squash merge.
    repo, d = tmp_path / "repo", str(tmp_path / "d")
    repo.mkdir()

    def commit(msg):
        (repo / "f").write_text(msg)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", msg)
        return _git(repo, "rev-parse", "HEAD")

    _git(repo, "init", "-q", "-b", "main")
    commit("base")
    _git(repo, "checkout", "-q", "-b", "first")
    read = commit("the first PR's work")
    _git(repo, "checkout", "-q", "-b", "stacked")
    head = commit("the stacked PR's own work")
    _git(repo, "checkout", "-q", "main")
    for n in range(3):
        rr.record(d, SLUG, "10", "ASK-5", "first", f"o_r__pr-10-{n}.md", read)
    rr.record(d, SLUG, "11", "ASK-5", "stacked", "o_r__pr-11-0.md", head)

    def count(branch):
        return rr.count(d, SLUG, "ASK-5", branch, head, str(repo), "main")

    assert count("stacked") == 4, "nothing is merged: the stacked PR carries the first PR's commits"
    commit("Repair what the first PR's work (#10) broke (ASK-5) (#12)")
    assert count("stacked") == 4, "a merge that only names PR 10 is not PR 10's merge"
    title = "the first PR's work (ASK-5) (#10)"
    commit(title)
    assert count("stacked") == 1, "PR 11's own round is what is left"
    assert count("first") == 1, "a later PR on the reused branch does not inherit the merged rounds"
    commit(f'Revert "{title}" (#13)')
    assert count("stacked") == 4, "a reverted merge is open work again"
    commit(f'Reapply "{title}" (#14)')
    assert count("stacked") == 1
    # no base branch to ask: every round counts, the safe side for a cap
    assert rr.count(d, SLUG, "ASK-5", "stacked", head, str(repo)) == 4


def test_an_own_title_revert_reads_the_deciding_lines_in_its_body(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def commit(subject, body=""):
        (repo / "f").write_text(subject)
        _git(repo, "add", "-A")
        args = ["commit", "-q", "-m", subject]
        if body:
            args += ["-m", body]
        _git(repo, *args)

    def merged():
        return rr._squash_merged(str(repo), "main", "888")

    _git(repo, "init", "-q", "-b", "main")
    commit("base")
    title = "ASK-5791: pin that KIPI_FLEET_API_KEYS=0 still meets the 45% plan stop (#888)"
    commit(title)
    assert merged() is True

    commit(
        "Revert the new 45% plan gate; the fleet uses the existing plan-billing file (ASK-5791) (#889)",
        f'* Revert "{title}"\n\n'
        "This reverts commit d05e56966103b5a1205812b762fa730770ac8dfc.\n\n"
        '* Revert "Fleet bills the Claude plan, stops at 45% weekly (ASK-5782) (#887)"',
    )
    assert merged() is False, "PR #889 names the reverted PR in its body, not its own title"

    commit("Discuss the plan gate (#890)", "This is only a prose mention of (#888)")
    assert merged() is False, "a prose mention is not a merge, revert or reapply"

    commit("Reapply the plan gate under its own title (#891)", f'Reapply "{title}"')
    assert merged() is True, "a body decision line need not have a bullet"

    commit("The last body line decides (#892)", f'Reapply "{title}"\n* Revert "{title}"')
    assert merged() is False, "the last line for this PR in one commit decides"

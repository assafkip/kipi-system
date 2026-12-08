"""ticket-staleness.py: the $0 pass over open tickets (ASK-6650).

Each test builds a tmp git repo and tmp JSONL files. Nothing reads a live
ledger, the spillover review's state, or Linear.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _load():
    spec = importlib.util.spec_from_file_location("ticket_staleness",
                                                  SCRIPTS / "ticket-staleness.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ts = _load()


def _git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True, env=env).stdout.strip()


@pytest.fixture
def world(tmp_path):
    r = tmp_path / "repo"
    (r / "src").mkdir(parents=True)
    _git(tmp_path, "init", "-q", "-b", "main", str(r))
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    for name in ("keep.py", "edit.py", "drop.py", "aside.md"):
        (r / "src" / name).write_text(f"{name}\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "init")
    filed_ref = _git(r, "rev-parse", "HEAD")
    (r / "src" / "edit.py").write_text("changed\n")
    _git(r, "rm", "-q", "src/drop.py")
    _git(r, "commit", "-qam", "later")
    repos = tmp_path / "repos.json"
    repos.write_text(json.dumps({"r": {"path": str(r), "branch": "main"}}))
    return {"repo": r, "filed_ref": filed_ref, "repos": json.loads(repos.read_text()),
            "repos_path": repos, "tmp": tmp_path}


def _assess(world, **row):
    return ts.assess({"id": "T-1", "repo": "r", **row}, world["repos"], ts.Trees())


def test_backfill_buckets_and_actions(world):
    ref = world["filed_ref"]
    keep = _assess(world, description="bug at src/keep.py:3", filing_ref=ref)
    assert (keep["source"], keep["bucket"], keep["action"]) == ("backfill", "unchanged", "not-fixed")
    edit = _assess(world, description="bug at src/edit.py:3", filing_ref=ref)
    assert (edit["bucket"], edit["action"]) == ("changed", "model")
    drop = _assess(world, description="bug at src/drop.py:3", filing_ref=ref)
    # gone is measured 3/5 obsolete: it must NOT be a close action.
    assert (drop["bucket"], drop["action"]) == ("gone", "model")
    none = _assess(world, description="no file named", filing_ref=ref)
    assert (none["source"], none["bucket"], none["action"]) == ("none", "unknown", "model")


def test_row_map_wins_over_marker_and_backfill(world):
    head_keep = _git(world["repo"], "rev-parse", "HEAD:src/keep.py")
    marker = ts.tf.marker({"src/edit.py": "0" * 40})
    got = _assess(world, fingerprint={"src/keep.py": head_keep},
                  description=f"src/edit.py\n{marker}", filing_ref=world["filed_ref"])
    assert (got["source"], got["bucket"]) == ("row", "unchanged")
    got = _assess(world, description=f"src/keep.py\n{marker}", filing_ref=world["filed_ref"])
    assert (got["source"], got["bucket"]) == ("marker", "changed")


def test_filing_ref_derived_from_filed_time(world):
    filed = _git(world["repo"], "log", "-1", "--format=%cI", world["filed_ref"])
    # Same-second commits make "before" ambiguous; this only checks the
    # derived ref is a real commit and the bucket is computed from it.
    got = _assess(world, description="src/keep.py:1", filed=filed)
    assert got["source"] == "backfill" and got["bucket"] == "unchanged"


def test_cited_bucket_ignores_files_named_in_passing(world):
    got = _assess(world, description="defect at src/keep.py:9, see also src/edit.py",
                  filing_ref=world["filed_ref"])
    assert got["bucket"] == "changed"          # edit.py moved
    assert got["bucket_cited"] == "unchanged"  # but the cited file did not


def test_unknown_repo_is_unknown_not_an_error(world):
    got = ts.assess({"id": "T", "repo": "nope", "description": "src/keep.py"},
                    world["repos"], ts.Trees())
    assert got["bucket"] == "unknown" and got["action"] == "model"


def test_verdict_head_ref_is_used_for_scoring(world, capsys):
    pop = world["tmp"] / "pop.jsonl"
    pop.write_text(json.dumps({"id": "T-1", "repo": "r",
                               "description": "src/edit.py:1"}) + "\n")
    ver = world["tmp"] / "ver.jsonl"
    # The judge read the tree at filing time as its head: edit.py unchanged there.
    ver.write_text(json.dumps({"id": "T-1", "action_now": "work",
                               "filing_ref": world["filed_ref"],
                               "head_ref": world["filed_ref"]}) + "\n")
    out = world["tmp"] / "out.jsonl"
    assert ts.main(["--population", str(pop), "--repos", str(world["repos_path"]),
                    "--out", str(out), "--verdicts", str(ver)]) == 0
    row = json.loads(out.read_text())
    assert row["bucket"] == "unchanged"
    assert "bucket=unchanged: n=1 work=1" in capsys.readouterr().out


# --- the consumer: linear-alert-triage.py puts the bucket in the prompt -------

def _load_triage():
    spec = importlib.util.spec_from_file_location("lat_fc", SCRIPTS / "linear-alert-triage.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


triage = _load_triage()


def _issue(world, desc):
    filed = _git(world["repo"], "log", "-1", "--format=%cI", world["filed_ref"])
    return {"identifier": "ASK-1", "title": "t", "description": desc,
            "createdAt": filed, "project": {"name": "P"}}


def test_triage_file_check_states_the_bucket(world):
    rows = [{"name": "P", "path": str(world["repo"])}]
    keep = ts.tf.marker({"src/keep.py": _git(world["repo"], "rev-parse", "HEAD:src/keep.py")})
    line = triage.file_check(_issue(world, f"bug src/keep.py:1\n{keep}"), rows)
    assert "byte-identical" in line and "src/keep.py" in line
    old = ts.tf.marker({"src/edit.py": _git(world["repo"], "rev-parse",
                                            f"{world['filed_ref']}:src/edit.py")})
    assert "changed since" in triage.file_check(_issue(world, f"src/edit.py:1\n{old}"), rows)


def test_triage_file_check_is_empty_when_it_cannot_tell(world):
    rows = [{"name": "P", "path": str(world["repo"])}]
    assert triage.file_check(_issue(world, "names no file"), rows) == ""
    assert triage.file_check(_issue(world, "src/keep.py:1"), []) == ""      # no repo row
    other = {**_issue(world, "src/keep.py:1"), "project": {"name": "Q"}}
    assert triage.file_check(other, rows) == ""                              # other project
    # A nameless registry row reads as project "": a ticket with no project
    # must not match it (the case that killed mutant T2).
    bare = {**_issue(world, "src/keep.py:1"), "project": None}
    assert triage.file_check(bare, [{"path": str(world["repo"])}]) == ""


def test_triage_prompt_carries_the_line_outside_the_alert_block():
    p = triage.TRIAGE_PROMPT.format(project="P", title="t", description="D",
                                    file_check="\nFILECHECK\n")
    assert p.index("FILECHECK") > p.index("----- END ALERT -----")


def test_triage_line_follows_the_cited_file(world):
    # Review round 2: only the context file moved; the cited one did not.
    rows = [{"name": "P", "path": str(world["repo"])}]
    # An explicit capture-time marker: a backfill from createdAt lands on HEAD
    # here (both commits share one second), which made "src/edit.py" read as
    # unchanged and this test pass without checking anything.
    at = lambda *ps: ts.tf.marker({p: _git(world["repo"], "rev-parse", f"{world['filed_ref']}:{p}")
                                   for p in ps})
    line = triage.file_check(_issue(world, "defect at src/keep.py:9, see also src/edit.py\n"
                                    + at("src/keep.py", "src/edit.py")), rows)
    assert "byte-identical" in line and "src/keep.py" in line and "src/edit.py" not in line
    # Review round 3: the line says which set it checked. Cap-ladder delta
    # review: the mentioned file changed, so the line must say a fix may sit
    # there, never only "they have not fixed it".
    assert "cites as file:line" in line and "a fix may sit there" in line
    calm = triage.file_check(_issue(world, "defect at src/keep.py:9, see also src/aside.md\n" + at("src/keep.py", "src/aside.md")), rows)
    assert "have not changed either" in calm and "a fix may sit there" not in calm
    gone = triage.file_check(_issue(world, "defect at src/keep.py:9, see also src/drop.py\n" + at("src/keep.py", "src/drop.py")), rows)
    assert "mentions are gone" in gone
    # Nit: a ticket that cites every file it names gets no tail at all.
    only = triage.file_check(_issue(world, "defect at src/keep.py:9"), rows)
    assert "mentions" not in only
    named = triage.file_check(_issue(world, "bug in src/keep.py"), rows)
    assert "this ticket names" in named and "mentions" not in named


def test_triage_line_never_cuts_a_path(world):
    rows = [{"name": "P", "path": str(world["repo"])}]
    many = {f"gone/very-long-detector-name-number-{i:02d}.py": "0" * 40 for i in range(8)}
    line = triage.file_check(_issue(world, " ".join(many) + "\n" + ts.tf.marker(many)), rows)
    assert "and 3 more" in line
    assert line.count("very-long-detector-name-number-") == 5
    assert "number-04.py and 3 more" in line


def test_triage_line_at_exactly_five_paths_has_no_more(world):
    # Review round 3: the "> 5" boundary survived a ">= 5" mutant.
    rows = [{"name": "P", "path": str(world["repo"])}]
    five = {f"gone/f{i}.py": "0" * 40 for i in range(5)}
    line = triage.file_check(_issue(world, " ".join(five) + "\n" + ts.tf.marker(five)), rows)
    assert line.count("gone/f") == 5 and "more" not in line


def test_triage_changed_line_names_only_moved_files(world):
    # PR #1053 review: 13 of 51 real "changed" tickets listed byte-identical
    # files after "changed since it was filed".
    rows = [{"name": "P", "path": str(world["repo"])}]
    fp = {p: _git(world["repo"], "rev-parse", f"{world['filed_ref']}:{p}")
          for p in ("src/keep.py", "src/edit.py")}
    line = triage.file_check(_issue(world, "see src/keep.py and src/edit.py\n" + ts.tf.marker(fp)), rows)
    assert "changed since" in line and "src/edit.py" in line and "src/keep.py" not in line


def test_triage_reads_only_the_text_the_model_sees(world):
    # PR #1053 review: a path past the prompt's 4000-char cut must not reach
    # the fact line, or it names a file the model was never shown.
    rows = [{"name": "P", "path": str(world["repo"])}]
    assert triage.file_check(_issue(world, "x" * 4100 + " bug at src/keep.py:1"), rows) == ""
    assert "src/keep.py" in triage.file_check(_issue(world, "bug at src/keep.py:1 " + "x" * 4100), rows)


def test_triage_keeps_the_marker_of_a_long_ticket(world):
    # PR #1053 round 2, major: the marker sits past the 4000-char cut; losing
    # it fell back to a backfill. The capture map must still decide.
    rows = [{"name": "P", "path": str(world["repo"])}]
    fp = {"src/edit.py": _git(world["repo"], "rev-parse", f"{world['filed_ref']}:src/edit.py")}
    line = triage.file_check(_issue(world, "bug in src/edit.py " + "x" * 4100 + "\n"
                                    + ts.tf.marker(fp)), rows)
    assert "changed since" in line and "src/edit.py" in line
    # Round 3, major: the cut lands INSIDE the marker. The map must still
    # come from the full description, never a dangling prefix + backfill.
    mk = ts.tf.marker(fp)
    pad = 4000 - len("bug in src/edit.py ") - len(mk) // 2
    inside = triage.file_check(_issue(world, "bug in src/edit.py " + "x" * pad + mk), rows)
    assert "changed since" in inside and "src/edit.py" in inside
    # Round 3, minor: a stamped file the model never sees is not named, and a
    # ticket with a marker never falls back to a backfill.
    hidden = triage.file_check(_issue(world, "x" * 4100 + " src/edit.py\n" + mk), rows)
    assert hidden == ""
    # The marker's own JSON is not ticket text: a cut just past its first key
    # must not make that key a "visible" file (kills mutant R1).
    cut_after_key = 4000 - (mk.index("src/edit.py") + len("src/edit.py") + 2)
    assert triage.file_check(_issue(world, "x" * cut_after_key + mk), rows) == ""
    # A ticket WITH a marker never backfills the files its text happens to
    # name: src/keep.py is visible but was not stamped (kills mutant R2).
    assert triage.file_check(_issue(world, "see src/keep.py " + "x" * 4100 + mk), rows) == ""


def test_triage_says_nothing_when_no_changed_file_can_be_named(world):
    # PR #1053 round 2: a null sha for a path absent at HEAD makes the ticket
    # "changed" with no moved file; never print "changed since it was filed: ."
    rows = [{"name": "P", "path": str(world["repo"])}]
    keep = _git(world["repo"], "rev-parse", "HEAD:src/keep.py")
    line = triage.file_check(_issue(world, "see src/keep.py and src/ghost.py\n" + ts.tf.marker(
        {"src/keep.py": keep, "src/ghost.py": None})), rows)
    assert line == ""

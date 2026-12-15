"""review_discipline: the shared later-round filter and the founder-owned cap record (ASK-6627).

Founder, 2026-12-15: "this can't be only enforced in prose. Must be code". These tests pin
the code half. Every test builds its own input in memory or under tmp_path; none reads a
live ledger, state dir or the real ~/.config.

Each filter test has a red case (the row must be dropped) AND a green control (the row next
to it must be kept), so a drop-everything filter and a keep-everything filter both fail.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import review_discipline as rd  # noqa: E402

DELTA = (
    "--- a/q/a.sh\n+++ b/q/a.sh\n@@ -10,2 +10,3 @@\n+x\n"
)


def row(sev, claim, loc):
    return rd.make_row(sev, claim, loc)


def reasons(drops):
    return {r[1]: why for r, why in drops}


def test_a_row_outside_the_delta_is_dropped_and_one_inside_is_kept():
    prior = [[row("major", "guard skips a symlink and reports success", "q/a.sh:40")]]
    inside = row("major", "a new defect drops the exit code", "q/a.sh:11")
    outside = row("major", "an old function has an off by one", "q/z.sh:900")
    drops = rd.drop_rows([inside, outside], prior, DELTA)
    assert reasons(drops) == {outside[1]: "cites no line of the delta"}


def test_a_closed_finding_reopened_is_dropped_and_a_still_live_reraise_is_kept():
    # Round 1 raised A and B; round 2 raised only A, so B was closed by round 2.
    A = row("major", "guard skips a symlink and reports success", "q/a.sh:40")
    B = row("major", "archived passes no timeout so the sweep hangs", "q/b.sh:108")
    prior = [[A, B], [row("major", "guard still skips a symlink and reports success", "q/a.sh:41")]]
    reopen = row("major", "archived passes no timeout so a hook hangs the sweep", "q/b.sh:110")
    live = row("major", "the guard skips a symlink and reports success", "q/a.sh:44")
    drops = rd.drop_rows([reopen, live], prior, DELTA)
    assert reasons(drops) == {reopen[1]: "reopens a finding an earlier round closed"}


def test_a_blocker_is_never_dropped():
    prior = [[row("major", "something", "q/a.sh:40")]]
    blocker = row("blocker", "loses data, far from the delta", "q/z.sh:900")
    assert rd.drop_rows([blocker], prior, DELTA) == []


def test_round_one_drops_nothing():
    assert rd.drop_rows([row("major", "anything", "q/z.sh:900")], [], DELTA) == []


def test_a_full_later_round_applies_closure_only():
    A = row("major", "guard skips a symlink and reports success", "q/a.sh:40")
    B = row("major", "archived passes no timeout so the sweep hangs", "q/b.sh:108")
    prior = [[A, B], [row("major", "guard still skips a symlink", "q/a.sh:41")]]
    far = row("major", "unrelated thing far away", "q/z.sh:900")
    assert rd.drop_rows([far], prior, None) == []   # no delta: scope rule off


def test_doc_mode_needs_a_cited_line_and_a_bare_file_does_not_count():
    doc = "P.md"
    diff = "--- a/P.md\n+++ b/P.md\n@@ -5,0 +6,2 @@\n+x\n+y\n"
    prior = [[row("major", "scope is unclear", f"{doc}:2")]]
    in_delta = row("major", "new section lacks a done criterion", f"{doc}:7")
    bare = row("major", "title is vague", doc)
    uncited = row("major", "risks are missing", "")
    got = reasons(rd.drop_rows([in_delta, bare, uncited], prior, diff, doc_mode=True, default_file=doc))
    assert got == {bare[1]: "cites no line of the delta", uncited[1]: "cites no line of the delta"}


def test_doc_mode_has_no_open_file_exemption_but_pr_mode_does():
    # One open finding on the file would exempt every later row of a one-file document.
    doc = "P.md"
    diff = "--- a/P.md\n+++ b/P.md\n@@ -5,0 +6,1 @@\n+x\n"
    prior = [[row("major", "scope is unclear", f"{doc}:2")]]
    far = row("major", "an unrelated gap far from the edit", f"{doc}:90")
    assert reasons(rd.drop_rows([far], prior, diff, doc_mode=True, default_file=doc))
    assert rd.drop_rows([far], prior, diff, doc_mode=False) == []


# ---- the CLI pr-verdict-lib.sh runs: same rows in, same `row<TAB>reason` out -----------

def test_cli_prints_the_dropped_row_and_reason(tmp_path):
    diff = tmp_path / "d.diff"
    diff.write_text(DELTA)
    env = {**os.environ,
           "KIPI_LRD_PRIOR": "major|prior thing|q/a.sh:40\n\x1e\n",
           "KIPI_LRD_CUR": "major|new far thing|q/z.sh:900\nmajor|new near thing|q/a.sh:11"}
    out = subprocess.run([sys.executable, "-I", str(SCRIPTS / "review_discipline.py"), str(diff)],
                         capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == ["major|new far thing|q/z.sh:900\tcites no line of the delta"]


def test_cli_with_an_unreadable_delta_drops_nothing_and_says_so(tmp_path):
    env = {**os.environ, "KIPI_LRD_PRIOR": "major|p|q/a.sh:40\n\x1e\n",
           "KIPI_LRD_CUR": "major|far|q/z.sh:900"}
    out = subprocess.run([sys.executable, "-I", str(SCRIPTS / "review_discipline.py"),
                          str(tmp_path / "missing.diff")], capture_output=True, text=True, env=env)
    assert out.stdout == "" and "unreadable" in out.stderr


# ---- the twin: kipi-dsse cannot import across plugin roots, so the bytes are pinned ----

def test_the_kipi_dsse_twin_is_byte_identical():
    twin = SCRIPTS.parents[1] / "kipi-dsse/scripts/review_discipline.py"
    assert twin.read_bytes() == (SCRIPTS / "review_discipline.py").read_bytes()


# ---- the founder-owned cap record (item d) --------------------------------------------

def _record(tmp_path, payload, mode=0o644):
    p = tmp_path / "review-cap-override.json"
    p.write_text(json.dumps(payload))
    p.chmod(mode)
    return str(p)


MINE = os.getuid()   # a fixture file is owned by the test user, so the test trusts that uid


def test_an_absent_record_grants_nothing(tmp_path):
    assert rd.read_cap_override("ASK-1", "standard", str(tmp_path / "none.json"), MINE) == 0


def test_a_root_owned_style_record_grants_its_rounds_to_its_issue_and_kind_only(tmp_path):
    p = _record(tmp_path, [{"id": "ASK-1", "kind": "standard", "extra_rounds": 2, "reason": "r"}])
    assert rd.read_cap_override("ASK-1", "standard", p, MINE) == 2
    assert rd.read_cap_override("ASK-2", "standard", p, MINE) == 0
    assert rd.read_cap_override("ASK-1", "adversarial", p, MINE) == 0
    p2 = _record(tmp_path, [{"id": "ASK-1", "kind": "any", "extra_rounds": 1}])
    assert rd.read_cap_override("ASK-1", "adversarial", p2, MINE) == 1


def test_a_record_owned_by_someone_else_is_ignored(tmp_path):
    p = _record(tmp_path, [{"id": "ASK-1", "kind": "any", "extra_rounds": 5}])
    assert rd.read_cap_override("ASK-1", "standard", p, trusted_uid=MINE + 1) == 0


def test_a_group_or_world_writable_record_is_ignored(tmp_path):
    p = _record(tmp_path, [{"id": "ASK-1", "kind": "any", "extra_rounds": 5}], mode=0o666)
    assert rd.read_cap_override("ASK-1", "standard", p, MINE) == 0


@pytest.mark.parametrize("payload", ["not json", {"id": "ASK-1"}, [{"id": "ASK-1", "kind": "any",
                                                                    "extra_rounds": "9"}],
                                     [{"id": "ASK-1", "kind": "any", "extra_rounds": True}],
                                     [{"id": "ASK-1", "kind": "any", "extra_rounds": -3}]])
def test_a_malformed_record_never_widens_the_cap(tmp_path, payload):
    p = tmp_path / "r.json"
    p.write_text(payload if isinstance(payload, str) else json.dumps(payload))
    p.chmod(0o644)
    assert rd.read_cap_override("ASK-1", "standard", str(p), MINE) == 0


def test_no_env_var_and_no_home_override_reaches_the_default_record(tmp_path, monkeypatch):
    # The default path comes from the password database. An agent that sets $HOME to a
    # directory it controls, or any ISSUE_/KIPI_ env var, must still read nothing.
    fake_home = tmp_path / "home"
    (fake_home / ".config/kipi/gate-locked").mkdir(parents=True)
    (fake_home / ".config/kipi/gate-locked" / rd.OVERRIDE_FILENAME).write_text(
        json.dumps([{"id": "ASK-1", "kind": "any", "extra_rounds": 9}]))
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("ISSUE_ALLOW_REVIEW_REPEAT", "1")
    # Pure path computation: the real record is never opened by a test.
    assert str(fake_home) not in rd._gate_locked_dir()
    assert rd._gate_locked_dir().endswith("/.config/kipi/gate-locked")


def test_the_refusal_prints_the_exact_founder_command():
    msg = rd.override_help("ASK-1", "standard")
    assert "sudo" in msg and "gate-locked" in msg and rd.OVERRIDE_FILENAME in msg
    assert "ASK-1" in msg

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = _load("parts_gate", "exec_ticket_gate.py")
dor = _load("parts_dor", "linear-dor-drafter.py")
reopen = _load("parts_reopen", "linear-not-done-reopen.py")
sync = _load("parts_sync", "linear-sync.py")
step0 = _load("parts_step0", "ticket_step0.py")

PARTS = ("## Definition of Ready\n- **Outcome:** all\n- **Parts:**\n"
         "  - [ ] Part 1: one\n  - [ ] Part 2: two\n  - [ ] Part 3: three\n")
STATES = [{"id": "sid-backlog", "name": "Backlog", "type": "backlog", "position": 0},
          {"id": "sid-done", "name": "Done", "type": "completed", "position": 2}]


def _issue(desc=PARTS, state="backlog", labels=("owner:sana",)):
    return {"id": "uuid-1", "identifier": "ASK-9001", "title": "fixture",
            "description": desc, "state": {"name": state, "type": state},
            "team": {"id": "team-1"}, "labels": {"nodes": [{"name": n} for n in labels]},
            "comments": {"nodes": [], "pageInfo": {"hasNextPage": False}},
            "attachments": {"nodes": []}}


def _merged(url, branch, n):
    return {"url": url, "createdAt": f"2026-01-0{n}T00:00:00Z",
            "metadata": {"status": "merged", "branch": branch, "mergedAt": f"2026-01-0{n}T01:00:00Z"}}


class FakeLinear:
    def __init__(self, issue):
        self.issue = issue
        self.writes = []

    def graphql(self, query, variables):
        if "issueUpdate" in query:
            update = variables.get("input") or {}
            self.writes.append(update)
            self.issue["description"] = update.get("description", self.issue["description"])
            if "stateId" in update:
                self.issue["state"] = {"id": update["stateId"]}
            return {"issueUpdate": {"success": True}}
        if "commentCreate" in query:
            return {"commentCreate": {"success": True}}
        if "team(" in query and "states(" in query:
            return {"team": {"states": {"nodes": STATES}}}
        if "teams(filter" in query:
            return {"teams": {"nodes": [{"id": "team-1"}]}}
        if "issues(filter" in query:
            return {"issues": {"nodes": [self.issue],
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        if "issue(id:" in query:
            return {"issue": self.issue}
        raise AssertionError(query[:100])


def test_parts_walk_one_at_a_time(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_STATE_DIR", str(tmp_path))
    ledger = tmp_path / "linear-worker-attempts.json"
    fake = FakeLinear(_issue(state="completed"))
    monkeypatch.setattr(sync, "graphql", fake.graphql)
    assert "This run's only work: Part 1: one" in gate.part_note(PARTS)
    worker = (SCRIPTS / "linear-worker.sh").read_text().splitlines()
    tag = next(line for line in worker if line.strip().startswith("PART_TAG="))
    out = subprocess.run(["bash", "-c", f'PART_NOTE="$1"\n{tag}\necho "$PART_TAG"', "x", gate.part_note(PARTS)],
                         capture_output=True, text=True)
    assert out.stdout == "part 1 of 3\n"
    for n in (1, 2):
        ledger.write_text(json.dumps({"ASK-9001": {"count": 2}}))
        fake.issue["attachments"]["nodes"].append(_merged(f"https://github.com/o/r/pull/{n}", "sana/ask-9001", n))
        decision = reopen.decide(fake.issue, {})
        reopen.apply_one(sync, fake.issue, decision, "sid-backlog", tmp_path / "p", tmp_path / "a")
        assert f"[x] Part {n}:" in fake.issue["description"] and fake.issue["state"]["id"] == "sid-backlog"
        assert "count" not in json.loads(ledger.read_text()).get("ASK-9001", {})
        fake.issue["state"] = {"type": "completed"}
        again = reopen.decide(fake.issue, {}, acted=json.loads((tmp_path / "a").read_text()))
        assert not again["reopen"] and "record" in again["why"]
    assert "This is the last part." in gate.part_note(fake.issue["description"])
    fake.issue["attachments"]["nodes"].append(_merged("https://github.com/o/r/pull/3", "sana/ask-9001", 3))
    decision = reopen.decide(fake.issue, {})
    assert not decision["reopen"] and decision["why"] == "Part 3: three landed, 0 still open"
    plan, _capped = reopen.split_plan([fake.issue], [decision])
    assert reopen.apply_one(sync, *plan[0], "sid-backlog", tmp_path / "p", tmp_path / "a") == "ticked"
    assert fake.issue["state"] == {"type": "completed"}
    assert "every listed part has merged" in gate.part_note(fake.issue["description"])


def test_another_branch_reopens_without_a_tick(tmp_path, monkeypatch):
    session = FakeLinear(_issue(state="completed"))
    session.issue["attachments"]["nodes"].append(_merged(
        "https://github.com/o/r/pull/9", "session/ask-9001", 1))
    d = reopen.decide(session.issue, {})
    assert d["reopen"] and not d["tick"]
    held = dict(session.issue, labels={"nodes": [{"name": "needs-scope"}]})
    assert "still open" not in reopen.decide(held, {})["why"]
    monkeypatch.setattr(sync, "graphql", session.graphql)
    monkeypatch.setattr(sync, "fresh_attempts", lambda _ident: 1 / 0)   # no part landed, no new attempts
    assert reopen.apply_one(sync, session.issue, d, "sid-backlog", tmp_path / "p", tmp_path / "a") == "reopened"


def test_done_lands_one_part_and_closes_at_the_last(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_STATE_DIR", str(tmp_path))
    ledger = tmp_path / "linear-worker-attempts.json"
    (tmp_path / "evidence.txt").write_text("ran: the part's check -> exit 0")
    args = argparse.Namespace(issue="ASK-9001", evidence_file=str(tmp_path / "evidence.txt"), agent="test")
    last = gate.land_part(gate.land_part(PARTS)[0])[0]
    sync._REQUEUE_STATE_CACHE.clear()
    for desc, state, part in ((PARTS, "sid-backlog", 1), (last, "sid-done", 3)):
        ledger.write_text(json.dumps({"ASK-9001": {"count": 2}}))
        fake = FakeLinear(_issue(desc=desc, state="started"))
        monkeypatch.setattr(sync, "graphql", fake.graphql)
        assert sync.cmd_done(args) == 0
        assert fake.issue["state"]["id"] == state and f"[x] Part {part}:" in fake.issue["description"]
        if state == "sid-backlog":
            assert "count" not in json.loads(ledger.read_text()).get("ASK-9001", {})


def test_a_landed_part_passes_step0(monkeypatch):
    cite = "q-system/.q-system/scripts/linear-sync.py"
    verdict = {"verdict": "already-built", "basis": "named-file", "cites": [cite]}
    monkeypatch.setattr(step0, "run_ground", lambda text: (verdict, ""))
    landed = step0.check("ASK-1", "Build linear-sync.py\n\n- [x] Part 1: build the script")
    opened = step0.check("ASK-1", "Build linear-sync.py\n\n- [ ] Part 1: build the script")
    assert (landed["decision"], landed["checked"], opened["decision"]) == ("pass", False, "stop")


def test_redraft_carries_landed_parts():
    landed = "  - [x] Part 1: one  "
    old = f"- **Parts:**\n{landed}\n  - [ ] Part 2: two"
    body = ("- **Parts:**\n  - [ ] Part 1: one\n"
            "  - [ ] Part 2: two\n  - [ ] Part 3: three\n  - [x] Part 9: stale")
    issue = _issue(desc=f"{dor.DOR_HEADING}\n{old}", labels=("needs-scope",))
    assert dor.apply_write(FakeLinear(issue), issue, "redraft", body, 1) is None
    written = issue["description"]
    assert written.count(landed) == 1
    assert written.index(landed) < written.index("  - [ ] Part 2: two")
    assert "  - [ ] Part 1: one\n" not in written and "Part 9: stale" not in written
    reworded = gate.carry_parts(old, "- **Parts:**\n- [ ] Part 01: said anew\n- [ ] Part 2: two")
    assert gate.ticket_parts(reworded) == [(True, "Part 1: one"), (False, "Part 2: two")]
    twice = "- [x] Part 1: one\n- [x] Part 1: more"
    assert gate.carry_parts(twice, "- [ ] Part 2: two") == f"{twice}\n- [ ] Part 2: two"
    no_open = "- **Parts:**\n- **Check:** ok"
    assert gate.carry_parts(old, no_open).splitlines()[1] == landed
    assert gate.carry_parts(old, "- **Outcome:** x").splitlines()[-2:] == ["- **Parts:**", landed]
    unchanged = body + "\n  - [x] Part 9: keep\n"
    assert gate.carry_parts("- **Parts:**\n- [ ] Part 1: old", unchanged) == unchanged


NO_PARTS = "draft has no Parts bullet, and the ticket is too big for one PR"
ONE_PART = "draft names one part, and the ticket is too big for one PR"
EMPTY_PARTS = "draft Parts bullet has no '- [ ] Part 1: ...' line"


@pytest.mark.parametrize("old,body,refusal,want", [
    ("", "- **Parts:**\n- [ ] Part 1: one", "", ""),
    ("", "- **Parts:**", "", EMPTY_PARTS),
    ("- [x] Part 1: one", "- **Outcome:** x", "", NO_PARTS),
    ("", "- **Outcome:** x", "- [ ] Part 1: one", NO_PARTS),
    ("", "- **Outcome:** x", "too big for one PR", NO_PARTS),
    ("", "- **Outcome:** x", "", ""),
    ("", "- [ ] Part 1: one", "too big for one PR", ONE_PART),
    ("- [x] Part 1: one", "- **Parts:**\n- [ ] Part 1: one", "", EMPTY_PARTS),
    ("- [x] Part 1: one", "- [ ] Part 1: said anew\n- [ ] Part 2: two", "",
     "draft gives the number of landed Part 1 to another text"),
    ("- [ ] Part 1: one", "- [x] Part 1: one\n- [ ] Part 2: two", "", "draft ticks Part 1, which has not merged"),
    ("", "- [ ] Part 1: one\n- [ ] Part 1: two", "", "draft has two open parts with the number 1"),
    ("- [x] Part 1: one\n- [ ] Part 2: two", "- [x] Part 1: anew\n- [ ] Part 4: rest", "", ""),
])
def test_parts_problem(old, body, refusal, want):
    assert dor.parts_problem(old, body, refusal) == want
    if "Part" not in body:  # the prompt offers the narrow answer only where the guard takes it
        assert dor.parts_route(old, refusal, "narrow") == (dor.NEEDS_PARTS if want else "narrow")


def test_uncut_redrafts_reach_terminal(tmp_path, monkeypatch):
    refusal = "Refused as unexecutable by the autonomous worker: the built change is too big for one PR."
    section = "- **Outcome:** keep this old scope"
    issue = _issue(desc=f"Intro\n\n{dor.DOR_HEADING}\n{section}\n",
                   labels=("needs-scope", "owner:sana"))
    issue["project"] = {"name": "project"}
    issue["comments"]["nodes"] = [{"body": refusal}]
    fake = FakeLinear(issue)
    calls = []

    def model(argv, **kwargs):
        calls.append(argv[2])
        return subprocess.CompletedProcess(argv, 0, "- **Outcome:** replacement without parts\n"
                                           "- **Files:** `src/a.py`\n**Energy:** Quick Win", "")

    monkeypatch.setattr(dor, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(dor, "_linear", lambda: fake)
    monkeypatch.setattr(dor, "claude_binary", lambda: "claude")
    monkeypatch.setattr(dor.lean_call, "run", model)
    for name in ("report_failures", "notify", "heartbeat"):
        monkeypatch.setattr(dor, name, lambda *a, **k: "none")
    monkeypatch.setattr(sys, "argv", ["linear-dor-drafter.py", "--apply", "--issue", "ASK-9001"])
    for n in (1, 2, 3):
        assert dor.main() == 0
        assert len(fake.writes) == n
        written = issue["description"]
        assert f"redrafts={n}" in written and section in written
        assert "replacement without parts" not in written
        assert "needs-scope" in dor.label_names(issue) and "removedLabelIds" not in fake.writes[-1]
    assert dor.main() == 0
    assert len(calls) == 3 and len(fake.writes) == 4
    written = issue["description"]
    assert dor.TERMINAL_NOTE in written and section in written
    assert f"> **Cause:** {refusal}" in written
    assert "**Next step:** cap-ladder.py" in written
    assert all(dor.NEEDS_PARTS in sent and dor.MAY_NARROW not in sent for sent in calls)
    assert f"> **Never written:** 3 of the 3 drafts, refused by the drafter, last: {NO_PARTS}" in written
    mixed = f"<!-- kipi-dor: redrafts=2 unwritten=1: {NO_PARTS} -->\n{dor.DOR_HEADING}\n- x\n"
    mixed = dor.rebuild_description(mixed, "y", 3)  # a later draft that was written keeps the count
    assert "1 of the 3 drafts" in dor.rebuild_description(mixed, "y", 3, terminal=True)
    assert "Never written" not in dor.rebuild_description("", "y", 3, terminal=True)
    assert dor.main() == 0
    assert len(calls) == 3 and len(fake.writes) == 4
    folded = dor.rebuild_description("", "x", 3, terminal=True, cause="one\n" + "x" * 700)
    cause = next(line for line in folded.splitlines() if line.startswith("> **Cause:**"))
    assert len(cause.removeprefix("> **Cause:** ")) == 600 and "one " in cause
    fake.issue = _issue(desc="Intro\n- [ ] Part 1: old")
    fake.issue["project"] = {"name": "project"}
    assert dor.main() == 0
    assert len(fake.writes) == 4 and len(calls) == 4 and dor.NEEDS_PARTS in calls[-1]


def test_plan_only_merge_lands_no_part(monkeypatch, capsys):
    url = "https://github.com/o/r/pull/9"
    for desc in (PARTS, gate.land_part(gate.land_part(PARTS)[0])[0]):
        for files in ([], ["docs/plan.md"]):
            issue = _issue(desc=desc, state="completed")
            issue["attachments"]["nodes"].append(_merged(url, "sana/ask-9001", 1))
            decision = reopen.decide(issue, {}, pr_files={url: files})
            assert decision["reopen"] and not decision["tick"]
            assert "changed no code file" in decision["why"]
        issue = _issue(desc=desc, state="completed")
        issue["attachments"]["nodes"].append(_merged(url, "sana/ask-9001", 2))
        decision = reopen.decide(issue, {}, pr_files={url: ["src/code.py"]})
        assert decision["tick"] and decision["reopen"] == (desc == PARTS)
        unread = reopen.decide(issue, {}, pr_files={url: None})
        assert not unread["reopen"] and not unread.get("tick") and "could not be read" in unread["why"]
    monkeypatch.setattr(reopen, "_load_sync", lambda: argparse.Namespace(
        graphql=FakeLinear(issue).graphql, linear_api_key=str))
    monkeypatch.setattr(reopen, "candidates", lambda *a: ["ASK-9001"])
    monkeypatch.setattr(reopen, "read_pr_files", lambda *a: open("/nonexistent"))
    reopen.main(["--json", "--log", "/nonexistent"])
    assert "could not be read" in json.loads(capsys.readouterr().out)["stays_done"][0]["why"]


def test_part_note_names_scope_file_without_step_number():
    note = gate.part_note(PARTS)
    assert "step 7" not in note and ".sana-needs-scope" in note


START_NEXT_PART_SETUP = r"""set -eo pipefail
WORK="$1"; SCRIPTS="$2"; HELPER="$3"
export REAL_GIT="$(command -v git)" REAL_PYTHON="$(command -v python3)"
cat > "$WORK/git" <<'GIT'
#!/bin/sh
cmd="$1"; if [ "$cmd" = -C ]; then cmd="$3"; fi
if [ "${FAIL_AT:-}" = "$cmd" ]; then case "$cmd" in ls-remote|rev-list) exit 128 ;; *) exit 1 ;; esac; fi
exec "$REAL_GIT" "$@"
GIT
cat > "$WORK/gh" <<'GH'
#!/bin/sh
[ "${FAIL_AT:-}" != gh ] || exit 1
case "$*" in *"--state merged"*) case "$*" in *"--base main"*) ;; *) exit 2 ;; esac ;; esac
printf '%s\n' "$STUB_MERGE_OID"
GH
cat > "$WORK/python3" <<'PY'
#!/bin/sh
[ "${FAIL_AT:-}" != salvage ] || exit 1
exec "$REAL_PYTHON" "$@"
PY
chmod +x "$WORK/git" "$WORK/gh" "$WORK/python3"
export PATH="$WORK:/usr/bin:/bin:/usr/local/bin" HOME="$WORK" KIPI_STATE_DIR="$WORK" TMPDIR="$WORK"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper.json"
printf '%s\n' "{\"salvage_dir\":\"$WORK/no-volume\",\"salvage_fallback_dir\":\"$WORK/salvage\",\"refuse_worktree_below_gb\":0}" > "$KIPI_WORKTREE_REAPER_CONFIG"
eval "$(sed -n '/^g() /,/^}/p; /^build() /,/^}/p' "$HELPER")"
D="$(build case)"; repo="$D/repo"; tree="$D/tree"; branch=sana/ask-9001
part1="$(g -C "$repo" rev-parse origin/sana/ask-9001)"
export STUB_MERGE_OID="$(g -C "$repo" rev-parse origin/main) $part1"
LOG="$WORK/part.log"; SCRIPT_DIR="$SCRIPTS"; DEFAULT_BRANCH=main; RUNNER_SENTINEL_EXCLUDES=(":(exclude).sana-needs-scope*")
say() { :; }
for fn in stage_runner_edits start_next_part; do
  eval "$(awk -v fn="$fn" 'index($0,fn "() {")==1{p=1} p{print} p&&$0=="}"{exit}' "$SCRIPTS/linear-worker.sh")"
done
g -C "$repo" worktree add -q -b "$branch" "$tree" "$part1"
reset_case() { g -C "$repo" push -q --force origin "$part1:refs/heads/$branch"; g -C "$tree" checkout -q -B "$branch" "$part1"; }
make_dirty() { printf 'kept bytes\n' > "$tree/uncommitted.txt"; printf 'tracked edit\n' >> "$tree/app.py"; }
part2() {
  printf 'two\n' > "$tree/part2.txt"; g -C "$tree" add part2.txt; g -C "$tree" commit -qm "Part 2"
  g -C "$tree" push -q origin "$branch"
  [ "$(g -C "$tree" diff --name-only origin/main...HEAD)" = part2.txt ]
}
build_part() { start_next_part "$tree" "$branch" ASK-9001; [ -z "$(g -C "$tree" diff --name-only origin/main...HEAD)" ]; part2; }
check_dirty() {
  before="$(g -C "$tree" rev-parse HEAD)"; make_dirty
  start_next_part "$tree" "$branch" "$1"
  [ -z "$(g -C "$tree" status --porcelain)" ]
  [ "$(g -C "$tree" symbolic-ref --short HEAD)" = "$branch" ]
  [ "${2:-}" != same ] || [ "$(g -C "$tree" rev-parse HEAD)" = "$before" ]
  ref="$(g -C "$tree" for-each-ref --format='%(refname)' "refs/kipi/next-part/$1" | grep -v -- -branch | tail -1)"
  [ "$(g -C "$tree" show "$ref:uncommitted.txt")" = "kept bytes" ]
  part2
}
"""


def run_start_next_part(tmp_path, script):
    helper = SCRIPTS / "test" / "test-worker-recut-diverged.sh"
    done = subprocess.run(["bash", "-c", START_NEXT_PART_SETUP + script, "_", str(tmp_path), str(SCRIPTS), str(helper)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr + "".join(f.read_text() for f in tmp_path.glob("part.log"))


def test_start_next_part_runs_in_real_git(tmp_path):
    run_start_next_part(tmp_path, r"""
build_part; g -C "$repo" push -q origin ":$branch"
g -C "$tree" checkout -q -B "$branch" "$part1"; build_part
g -C "$repo" push -q origin ":$branch"; g -C "$tree" checkout -q -B "$branch" origin/main
before="$(g -C "$tree" rev-parse HEAD)"; start_next_part "$tree" "$branch" ASK-9001
[ "$(g -C "$tree" rev-parse HEAD)" = "$before" ]
# No merged PR: even a dirty first part is left alone.
reset_case; make_dirty; export STUB_MERGE_OID=""
start_next_part "$tree" "$branch" ASK-9001
[ -f "$tree/uncommitted.txt" ]; grep -q 'tracked edit' "$tree/app.py"
export STUB_MERGE_OID="$(g -C "$repo" rev-parse origin/main) $part1"
# Dirty landed part; already complete with a joined old branch; complete without one.
reset_case; check_dirty ASK-9303
reset_case; start_next_part "$tree" "$branch" ASK-9001; check_dirty ASK-9304 same
reset_case; g -C "$repo" push -q origin ":$branch"; g -C "$tree" checkout -q -B "$branch" origin/main
check_dirty ASK-9314 same
# A real conflict is resolved only by ending the operation after the snapshot.
reset_case; g -C "$tree" checkout -qb conflict-side
printf 'side\n' > "$tree/conflict.txt"; g -C "$tree" add conflict.txt; g -C "$tree" commit -qm side
g -C "$tree" checkout -q "$branch"; printf 'ours\n' > "$tree/conflict.txt"
g -C "$tree" add conflict.txt; g -C "$tree" commit -qm ours; g -C "$tree" merge conflict-side >/dev/null 2>&1 || true
[ -n "$(g -C "$tree" ls-files -u)" ]; check_dirty ASK-9305
[ ! -e "$(g -C "$tree" rev-parse --absolute-git-dir)/MERGE_HEAD" ]
# Detached HEAD keeps the old branch commit, then checks out the computed target.
reset_case; start_next_part "$tree" "$branch" ASK-9001; branch_before="$(g -C "$tree" rev-parse HEAD)"
g -C "$tree" checkout -q --detach HEAD; check_dirty ASK-9315
branch_ref="$(g -C "$tree" for-each-ref --format='%(refname)' "refs/kipi/next-part/ASK-9315" | grep -- -branch)"
[ "$(g -C "$tree" rev-parse "$branch_ref")" = "$branch_before" ]
""")


def test_start_next_part_leaves_no_half_state(tmp_path):
    run_start_next_part(tmp_path, r"""
for point in gh ls-remote fetch rev-parse rev-list commit-tree status salvage checkout; do
  reset_case; before="$(g -C "$tree" rev-parse HEAD)"; PART_WHY=""; export FAIL_AT="$point"
  rc=0; start_next_part "$tree" "$branch" ASK-9001 || rc=$?; unset FAIL_AT
  [ "$rc" = 1 ]; [ -n "$PART_WHY" ]; [ "$(g -C "$tree" rev-parse HEAD)" = "$before" ]
  [ -z "$(g -C "$tree" status --porcelain)" ]; build_part
done
for point in write-tree update-ref; do
  reset_case; before="$(g -C "$tree" rev-parse HEAD)"; make_dirty; export FAIL_AT="$point"
  rc=0; start_next_part "$tree" "$branch" ASK-9001 || rc=$?; unset FAIL_AT
  [ "$rc" = 1 ]; [ -n "$PART_WHY" ]; [ "$(g -C "$tree" rev-parse HEAD)" = "$before" ]
  [ -f "$tree/uncommitted.txt" ]; g -C "$tree" reset --hard -q HEAD; g -C "$tree" clean -fdq
done
# Pushed after the merge, not on top of it: outside the join, so kept on a ref and named.
say() { printf '%s\n' "$*" >> "$WORK/said.txt"; }
reset_case; start_next_part "$tree" "$branch" ASK-9401; [ ! -e "$WORK/said.txt" ]
reset_case; printf 'late\n' > "$tree/late.txt"; g -C "$tree" add late.txt; g -C "$tree" commit -qm late
g -C "$tree" push -q origin "$branch"; g -C "$tree" checkout -q -B "$branch" "$part1"
start_next_part "$tree" "$branch" ASK-9402
[ ! -e "$tree/late.txt" ]; ref="$(g -C "$tree" for-each-ref --format='%(refname)' refs/kipi/next-part/ASK-9402)"
[ "$(g -C "$tree" show "$ref:late.txt")" = late ]; grep -q "$ref" "$WORK/said.txt"
# Saved next-part work on the remote still wins after main advances.
reset_case; g -C "$repo" worktree remove -f "$tree"; g -C "$repo" worktree add -q -B "$branch" "$tree" origin/main
build_part; saved="$(g -C "$tree" rev-parse HEAD)"
printf 'main advanced\n' > "$repo/main3.txt"; g -C "$repo" add main3.txt; g -C "$repo" commit -qm "Main advances again"; g -C "$repo" push -q origin main
g -C "$repo" worktree remove -f "$tree"; g -C "$repo" worktree add -q -B "$branch" "$tree" origin/main
start_next_part "$tree" "$branch" ASK-9001
[ "$(g -C "$tree" rev-parse HEAD)" = "$saved" ]; [ -f "$tree/part2.txt" ]
""")

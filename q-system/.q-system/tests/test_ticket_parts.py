import argparse
import importlib.util
import json
import subprocess
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = _load("parts_gate", "exec_ticket_gate.py")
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

    def graphql(self, query, variables):
        if "issueUpdate" in query:
            update = variables.get("input") or {}
            self.issue["description"] = update.get("description", self.issue["description"])
            if "stateId" in update:
                self.issue["state"] = {"id": update["stateId"]}
            return {"issueUpdate": {"success": True}}
        if "commentCreate" in query:
            return {"commentCreate": {"success": True}}
        if "team(" in query and "states(" in query:
            return {"team": {"states": {"nodes": STATES}}}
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

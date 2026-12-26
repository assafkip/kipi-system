import argparse
import importlib.util
import json
import subprocess
import sys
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
dor = _load("parts_dor", "linear-dor-drafter.py")

PARTS = ("## Definition of Ready\n- **Outcome:** all\n- **Parts:**\n"
         "  - [ ] Part 1: one\n  - [ ] Part 2: two\n  - [ ] Part 3: three\n")
STATES = [{"id": "sid-backlog", "name": "Backlog", "type": "backlog", "position": 0},
          {"id": "sid-done", "name": "Done", "type": "completed", "position": 2}]


def _issue(desc=PARTS, state="backlog", labels=("owner:sana",)):
    return {"id": "uuid-1", "identifier": "ASK-9001", "title": "fixture",
            "description": desc, "state": {"name": state, "type": state},
            "team": {"id": "team-1"}, "project": {"name": "kipi-system"},
            "labels": {"nodes": [{"name": n} for n in labels]},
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
            if update.get("stateId"):
                self.issue["state"] = {"id": update["stateId"]}
            return {"issueUpdate": {"success": True}}
        if "commentCreate" in query:
            return {"commentCreate": {"success": True}}
        if "team(" in query and "states(" in query:
            return {"team": {"states": {"nodes": STATES}}}
        if "teams(" in query:
            return {"teams": {"nodes": [{"id": "team-1"}]}}
        if "issues(" in query:
            return {"issues": {"nodes": [self.issue], "pageInfo": {"hasNextPage": False}}}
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
        url = f"https://github.com/o/r/pull/{n}"
        fake.issue["attachments"]["nodes"].append(_merged(url, "sana/ask-9001", n))
        decision = reopen.decide(fake.issue, {}, pr_files={url: ["src/a.py"]})
        reopen.apply_one(sync, fake.issue, decision, "sid-backlog",
                         tmp_path / "pending.json", tmp_path / "acted.json")
        assert f"[x] Part {n}:" in fake.issue["description"] and fake.issue["state"]["id"] == "sid-backlog"
        assert "count" not in json.loads(ledger.read_text()).get("ASK-9001", {})
        fake.issue["state"] = {"type": "completed"}
        again = reopen.decide(fake.issue, {}, acted=json.loads((tmp_path / "acted.json").read_text()),
                              pr_files={url: ["src/a.py"]})
        assert not again["reopen"] and "record" in again["why"]
    assert "This is the last part." in gate.part_note(fake.issue["description"])
    url = "https://github.com/o/r/pull/3"
    fake.issue["attachments"]["nodes"].append(_merged(url, "sana/ask-9001", 3))
    decision = reopen.decide(fake.issue, {}, pr_files={url: ["src/a.py"]})
    assert not decision["reopen"] and decision["why"] == "the last part landed"
    note = gate.part_note(fake.issue["description"].replace("[ ] Part 3", "[x] Part 3"))
    assert "every listed part has merged" in note


def test_another_branch_reopens_without_a_tick():
    session = FakeLinear(_issue(state="completed"))
    session.issue["attachments"]["nodes"].append(_merged(
        "https://github.com/o/r/pull/9", "session/ask-9001", 1))
    d = reopen.decide(session.issue, {})
    assert d["reopen"] and not d["tick"]
    held = dict(session.issue, labels={"nodes": [{"name": "needs-scope"}]})
    assert "still open" not in reopen.decide(held, {})["why"]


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


def test_a_plan_only_worker_merge_reopens_without_a_tick():
    url = "https://github.com/o/r/pull/10"
    last = PARTS.replace("[ ] Part 1: one", "[x] Part 1: one")
    last = last.replace("[ ] Part 2: two", "[x] Part 2: two")
    for desc, files in ((PARTS, ["docs/plan.md"]), (PARTS, None),
                        (last, ["docs/plan.md"]), (last, None)):
        session = FakeLinear(_issue(desc=desc, state="completed"))
        session.issue["attachments"]["nodes"].append(
            _merged(url, "sana/ask-9001", 1))
        d = reopen.decide(session.issue, {}, pr_files={url: files})
        assert d["reopen"] and d["label"] == reopen.PARTS and not d["tick"]
        assert "changed no code file" in d["why"]


def test_redraft_keeps_landed_parts_and_refuses_an_empty_parts_bullet():
    old = ("## Definition of Ready\n- **Outcome:** old\n- **Parts:**\n"
           "  - [x] Part 1: one\n  - [ ] Part 2: old two\n")
    fake = FakeLinear(_issue(desc=old, labels=("owner:sana", "needs-scope")))
    body = ("- **Outcome:** new\n- **Parts:**\n"
            "  - [ ] Part 2: new two\n  - [ ] Part 3: new three\n")
    assert dor.apply_write(fake, fake.issue, "redraft", body, 1) is None
    lines = fake.issue["description"].splitlines()
    assert "  - [x] Part 1: one" in lines
    assert lines.index("  - [x] Part 1: one") < lines.index("  - [ ] Part 2: new two")
    assert dor.parts_problem("- **Parts:**\n  - [x] Part 1: done") and dor.parts_problem(body) == ""


def test_terminal_note_names_the_cause_and_the_next_actor(tmp_path, monkeypatch):
    desc = ("<!-- kipi-dor: redrafts=3 -->\n## Definition of Ready\n"
            "- **Outcome:** old\n- **Not doing:** nothing\n")
    fake = FakeLinear(_issue(desc=desc, labels=("owner:sana", "needs-scope")))
    fake.issue["comments"]["nodes"].append({"body": "Refused as unexecutable: too big"})
    monkeypatch.setattr(dor, "_linear", lambda: fake)
    monkeypatch.setattr(dor, "STATE", tmp_path / "dor-state.json")
    monkeypatch.setattr(dor, "draft_one", None)
    monkeypatch.setattr(sys, "argv", ["linear-dor-drafter.py", "--apply", "--issue", "ASK-9001"])
    assert dor.main() == 0
    written = fake.issue["description"]
    assert "Refused as unexecutable: too big" in written and "agent sana (owner:sana)" in written
    assert "needs-scope" in [n["name"] for n in fake.issue["labels"]["nodes"]]
    writes = len(fake.writes)
    assert dor.main() == 0
    assert len(fake.writes) == writes


def _git(cwd, *args):
    cmd = ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


def test_start_next_part_runs_in_real_git(tmp_path):
    helper = SCRIPTS / "test" / "test-worker-recut-diverged.sh"
    script = r"""set -eo pipefail
WORK="$1"
SCRIPTS="$2"
HELPER="$3"
cat > "$WORK/gh" <<'GH'
#!/bin/sh
printf '%s\n' "$STUB_MERGE_OID"
GH
chmod +x "$WORK/gh"
export PATH="$WORK:/usr/bin:/bin:/usr/local/bin"
export HOME="$WORK" KIPI_STATE_DIR="$WORK" TMPDIR="$WORK"
# The worker commits as the user of the machine. An empty HOME has none; only a Mac guesses one.
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper.json"
printf '%s\n' "{\"salvage_dir\":\"$WORK/no-volume\",\
\"salvage_fallback_dir\":\"$WORK/salvage\",\"refuse_worktree_below_gb\":0}" \
  > "$KIPI_WORKTREE_REAPER_CONFIG"
eval "$(sed -n '/^g() /,/^}/p; /^build() /,/^}/p' "$HELPER")"
D="$(build case)"
repo="$D/repo"
tree="$D/tree"
branch=sana/ask-9001
part1="$(g -C "$repo" rev-parse origin/sana/ask-9001)"
export STUB_MERGE_OID="$(g -C "$repo" rev-parse origin/main)"
LOG="$WORK/part.log"
SCRIPT_DIR="$SCRIPTS"
DEFAULT_BRANCH=main
RUNNER_SENTINEL_EXCLUDES=()
eval "$(awk 'index($0,"start_next_part() {")==1{p=1} p{print} p&&$0=="}"{exit}' \
  "$SCRIPTS/linear-worker.sh")"
g -C "$repo" worktree add -q -b "$branch" "$tree" "$part1"
build_part() {
  g -C "$tree" checkout -q -B "$branch" "$1"
  start_next_part "$tree" "$branch" ASK-9001
  [ -z "$(g -C "$tree" diff --name-only origin/main...HEAD)" ]
  printf 'two\n' > "$tree/part2.txt"
  g -C "$tree" add part2.txt
  g -C "$tree" commit -qm "Part 2"
  g -C "$tree" push -q origin "$branch"
  [ "$(g -C "$tree" diff --name-only origin/main...HEAD)" = part2.txt ]
}
build_part "$part1"
g -C "$repo" push -q origin ":$branch"
build_part "$part1"
g -C "$tree" checkout -q -B "$branch" origin/main
before="$(g -C "$tree" rev-parse HEAD)"
start_next_part "$tree" "$branch" ASK-9001
[ "$(g -C "$tree" rev-parse HEAD)" = "$before" ]
g -C "$tree" checkout -q -B "$branch" "$part1"
printf 'dirty\n' > "$tree/dirty.txt"
rc=0
start_next_part "$tree" "$branch" ASK-9001 || rc=$?
[ "$rc" = 1 ]
case "$PART_WHY" in *worktree-reaper.py*) ;; *) exit 1 ;; esac"""
    done = subprocess.run(["bash", "-c", script, "_", str(tmp_path), str(SCRIPTS), str(helper)],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr + "".join(f.read_text() for f in tmp_path.glob("part.log"))

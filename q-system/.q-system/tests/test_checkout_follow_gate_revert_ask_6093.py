"""ASK-6093: a checkout the rule gate wrote in is still followed.

The scar. From 2026-12-09 the rule gate reverted one section of ~/projects/kipi-system's
CLAUDE.md, because PR #1036 merged it with no Rule-ID. checkout-follow.py read that as
somebody's edit and refused on every tick, so on 2026-12-22 the checkout was 27 commits
behind and no script would ever have moved it. Right behind it sat a second hold with the
same shape: instance-registry.json carried a machine-local row and origin had changed the
file.

THE REVERT IS MADE BY THE REAL GATE (gates/rule-gate/rule_gate.py run as a PostToolUse hook
with HOME set to the fixture), never typed here: the claim under test is that this script
recognises what that one writes.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "q-system" / ".q-system" / "scripts" / "checkout-follow.py"
GATE = REPO / "gates" / "rule-gate" / "rule_gate.py"
GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")

INSTALLED = "# Title\n\nintro\n\n## Commands\n- `/old`\n\n## Last\nend\n"
MERGED = INSTALLED.replace("- `/old`", "- `/new`")
ROW = {"name": "local-one", "path": "/x/local-one", "subtree_prefix": "q-system",
       "instance_q_dir": None, "type": "subtree", "has_git": True}
REG = "instance-registry.json"


def _env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t", PYTHONDONTWRITEBYTECODE="1")
    env.update(extra)
    return env


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], env=_env(), capture_output=True,
                          text=True, check=True).stdout.strip()


def _dump(rows, **more):
    return json.dumps({"instances": rows, **more}, indent=2) + "\n"


class World:
    def __init__(self, tmp: Path, mode: str):
        self.tmp, self.home = tmp, tmp / "home"
        self.home.mkdir()
        origin, self.seed, self.run = tmp / "origin.git", tmp / "seed", self.home / "run"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True, env=_env())
        subprocess.run(["git", "clone", "-q", str(origin), str(self.seed)], check=True, env=_env())
        git(self.seed, "checkout", "-q", "-b", "main")
        self.push({"CLAUDE.md": INSTALLED, "job.sh": "v1\n", REG: _dump([{"name": "a"}])})
        subprocess.run(["git", "clone", "-q", str(origin), str(self.run)], check=True, env=_env())
        self._baseline()
        self.pages = tmp / "pages.log"
        notify = tmp / "notify.sh"
        notify.write_text(f'#!/bin/bash\nprintf "%s\\n" "$1" >> "{self.pages}"\n')
        (tmp / "registry.json").write_text(
            json.dumps({"skeleton": {"path": str(self.run)}, "instances": []}))
        row = {"source": "skeleton", "mode": mode, "upstream": "origin/main", "branch": "main",
               "page": True, "clean_required": True, "allow_dirty": [REG],
               "carry_rows": REG, "why": "fixture"}
        (tmp / "policy.json").write_text(json.dumps({"targets": {"run": row}}))
        self.env = _env(HOME=str(self.home), KIPI_CHECKOUT_FOLLOW_POLICY=str(tmp / "policy.json"),
                        KIPI_INSTANCE_REGISTRY=str(tmp / "registry.json"),
                        KIPI_CHECKOUT_FOLLOW_STATE=str(tmp / "state"), KIPI_NOTIFY=str(notify))

    def _baseline(self):
        """The gate's install baseline, in its own format, taken while CLAUDE.md was INSTALLED."""
        code = ("import importlib.util,json,sys;s=importlib.util.spec_from_file_location('g',sys.argv[1]);"
                "g=importlib.util.module_from_spec(s);s.loader.exec_module(g);"
                "t=g.read_text(sys.argv[2]);r=[(h,g.shash(h,b),b) for h,b in g.sections(t)];"
                "print(json.dumps({'sections':{x:[h,b] for h,x,b in r},"
                "'files':{sys.argv[3]:[[h,x] for h,x,b in r]}}))")
        f = self.run / "CLAUDE.md"
        out = subprocess.run([sys.executable, "-c", code, str(GATE), str(f), os.path.realpath(f)],
                             env=_env(HOME=str(self.home)), capture_output=True, text=True,
                             check=True).stdout
        lock = self.home / ".config/kipi/gate-locked"
        lock.mkdir(parents=True)
        (lock / "baseline-v2.json").write_text(out)

    def push(self, files):
        for name, text in files.items():
            (self.seed / name).parent.mkdir(parents=True, exist_ok=True)
            (self.seed / name).write_text(text)
        git(self.seed, "add", "-A")
        git(self.seed, "commit", "-q", "-m", "c")
        git(self.seed, "push", "-q", "origin", "main")

    def gate(self):
        """One tool call in the run checkout, judged by the real gate."""
        call = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": "s",
                "cwd": str(self.run)}
        r = subprocess.run([sys.executable, str(GATE)], env=_env(HOME=str(self.home)), text=True,
                           capture_output=True, input=json.dumps(call))
        assert "repaired" in r.stdout, r.stdout + r.stderr

    def tick(self):
        r = subprocess.run([sys.executable, str(SCRIPT)], env=self.env, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout

    def behind(self):
        return int(git(self.run, "rev-list", "--count", "HEAD..origin/main"))

    def state(self):
        return json.loads((self.tmp / "state" / "run.json").read_text())

    def copies(self):
        return sorted((self.tmp / "state" / "levelled").glob("*"))

    def text(self, name="CLAUDE.md"):
        return (self.run / name).read_text()


@pytest.fixture
def world(tmp_path):
    return World(tmp_path, "ff")


def reverted(w, files=None):
    """HEAD holds the merged section, the gate has reverted it, origin is one ahead."""
    w.push(files or {"CLAUDE.md": MERGED})
    git(w.run, "pull", "-q", "--ff-only")
    w.gate()
    assert git(w.run, "status", "--porcelain")
    w.push({"job.sh": "v2\n"})


@pytest.mark.parametrize("mode", ["ff", "detach", "merge"])
def test_a_gate_revert_never_holds_the_checkout(tmp_path, mode):
    w = World(tmp_path, mode)
    reverted(w)
    if mode == "detach":
        git(w.run, "checkout", "-q", "--detach")
    if mode == "merge":  # merge holds only on a path the merge itself changes
        w.push({"CLAUDE.md": MERGED.replace("intro", "origin intro")})
    before = w.text()
    assert before == INSTALLED
    out = w.tick()
    assert w.behind() == 0, out
    assert "rule gate" in out and "CLAUDE.md" in out
    assert "`/new`" in w.text()
    assert [c.read_text() for c in w.copies()] == [before]
    assert not w.pages.exists()


@pytest.mark.parametrize("mode", ["ff", "detach"])
def test_a_tool_call_in_the_middle_of_the_move_does_not_stop_it(tmp_path, mode):
    """The first deployed run, 2026-12-22 17:56:18: this script put HEAD's text back, a
    session's tool call made the gate revert it in the same second, and git refused. Here
    git's own post-checkout hook runs the real gate the moment the file is levelled."""
    w = World(tmp_path, mode)
    reverted(w)
    # Without this git has nothing to refuse, and the test passed on the code that raced.
    w.push({"CLAUDE.md": MERGED + "\nmore\n"})
    if mode == "detach":
        git(w.run, "checkout", "-q", "--detach")
    call = tmp_path / "call.json"
    call.write_text(json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash",
                                "session_id": "s", "cwd": str(w.run)}))
    hook = w.run / ".git/hooks/post-checkout"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f'#!/bin/bash\n[ "$3" = 0 ] || exit 0\necho x >> "{tmp_path}/fired"\n'
                    f'HOME="{w.home}" "{sys.executable}" "{GATE}" < "{call}" >/dev/null\n')
    hook.chmod(0o755)
    out = w.tick()
    assert (tmp_path / "fired").exists(), "the gate never ran inside the move"
    assert w.text() == INSTALLED, "the gate did not write; nothing raced"
    assert w.behind() == 0, out


def test_a_refused_move_leaves_nothing_staged(world):
    reverted(world)
    world.push({"in-the-way.txt/new.txt": "origin\n", "CLAUDE.md": MERGED + "\nmore\n"})
    # A file where main needs a directory: git still refuses this one.
    (world.run / "in-the-way.txt").write_text("untracked local\n")
    world.tick()
    assert world.behind() == 2 and git(world.run, "diff", "--cached", "--name-only") == ""


def test_a_new_rule_file_the_gate_removed_is_levelled(world):
    reverted(world, {".claude/rules/new.md": "# New\nprose only\n"})
    assert not (world.run / ".claude/rules/new.md").exists()
    world.tick()
    assert world.behind() == 0
    assert (world.run / ".claude/rules/new.md").exists()


def test_KNOWN_ANSWER_a_persons_edit_upstream_also_changed_is_still_held(world):
    (world.run / "CLAUDE.md").write_text(INSTALLED.replace("intro", "his words"))
    world.push({"CLAUDE.md": INSTALLED.replace("intro", "origin words")})
    world.tick()
    assert world.behind() == 1 and world.state()["state"] == "dirty"
    assert "his words" in world.text()


def test_one_typed_word_on_top_of_a_gate_revert_holds(world):
    reverted(world)
    (world.run / "CLAUDE.md").write_text(INSTALLED.replace("intro", "his words"))
    world.tick()
    assert world.behind() == 1 and "his words" in world.text() and not world.copies()


def test_the_same_bytes_with_no_gate_record_hold(world):
    """A person can type the same revert. Without the gate's own record it is theirs."""
    reverted(world)
    for q in (world.home / ".config/kipi/rule-gate/quarantine").glob("*"):
        q.unlink()
    world.tick()
    assert world.behind() == 1 and world.text() == INSTALLED


def test_a_staged_revert_holds(world):
    reverted(world)
    git(world.run, "add", "CLAUDE.md")
    world.tick()
    assert world.behind() == 1


def test_beside_real_dirt_nothing_is_touched_and_the_hold_names_the_real_writer(world):
    reverted(world)
    (world.run / "job.sh").write_text("local\n")
    world.tick()
    d = world.state()["detail"]
    assert world.behind() == 1 and world.text() == INSTALLED
    assert "run checkout: job.sh" in d and "rule gate" in d


# ---- the machine-local registry rows -------------------------------------------------

def registry(w, text, upstream=None):
    (w.run / REG).write_text(text)
    w.push({REG: upstream or _dump([{"name": "b"}], eliminated=[{"name": "a"}])})


def test_a_machine_local_row_is_carried_over_the_move(world):
    registry(world, _dump([{"name": "a"}, ROW]))
    out = world.tick()
    assert world.behind() == 0, out
    assert json.loads(world.text(REG)) == {
        "instances": [{"name": "b"}, ROW], "eliminated": [{"name": "a"}]}
    assert "carried 1 machine-local row" in out


@pytest.mark.parametrize("local", [
    _dump([{"name": "a", "dispatch": True}, ROW]),
    _dump([ROW]),
    _dump([{"name": "a"}, ROW], note="typed"),
    _dump([{"name": "a"}, dict(ROW, linear_project="x")]),
    '{"instances": [',
], ids=["row-edited", "row-removed", "other-key", "not-the-writers-shape", "half-written"])
def test_any_other_registry_edit_holds_and_is_kept(world, local):
    registry(world, local)
    world.tick()
    assert world.behind() == 1 and world.text(REG) == local


def test_a_row_origin_already_names_holds(world):
    registry(world, _dump([{"name": "a"}, ROW]), _dump([{"name": "a"}, dict(ROW, path="/y")]))
    world.tick()
    assert world.behind() == 1


def test_a_refused_move_puts_the_local_rows_back(world):
    local = _dump([{"name": "a"}, ROW])
    registry(world, local)
    world.push({"in-the-way.txt/new.txt": "origin\n"})
    # A file where main needs a directory: git still refuses this one.
    (world.run / "in-the-way.txt").write_text("untracked local\n")
    world.tick()
    assert world.behind() == 2 and world.text(REG) == local

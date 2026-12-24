"""ASK-6034: a fleet builder writes in its own tree, and the kernel refuses the rest.

The box is macOS sandbox-exec, so the cases that ask the kernel run on the Mac, where every fleet build
runs. The profile's text, the two launch lines and the refusal to build without a box are checked anywhere.

The system's temp folders are open in the box. So "outside" here is a folder made next to this file and
removed again: a target under /var/folders would be writable and every refusal test would be red.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import shutil
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
BOX, DOOR = SCRIPTS / "build_box.py", SCRIPTS / "fleet-run.sh"
spec = importlib.util.spec_from_file_location("build_box_under_test", BOX)
build_box = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_box)

kernel = pytest.mark.skipif(sys.platform != "darwin" or build_box.already_closed(),
                            reason="needs macOS sandbox-exec, which does not start inside another box")


def git(tree, *a):
    return subprocess.run(["git", "-C", str(tree), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                          check=True, capture_output=True, text=True).stdout


@pytest.fixture
def outside():
    d = Path(tempfile.mkdtemp(prefix=".build-box-test-", dir=Path(__file__).parent))
    yield d
    shutil.rmtree(d, True)


@pytest.fixture
def world(outside):
    """A main checkout, the build's linked worktree and a second lane's, all outside the temp folders."""
    git(outside, "init", "-q", "-b", "main", "main")
    git(outside / "main", "commit", "-q", "--allow-empty", "-m", "base")
    for lane in ("build", "other"):
        git(outside / "main", "worktree", "add", "-q", "-b", lane, str(outside / lane))
    return outside


def boxed(tree, cmd, seat="opencode", **env):
    return subprocess.run([sys.executable, str(BOX), "run", "--tree", str(tree), "--seat", seat, "--", "/bin/bash", "-c", cmd],
                          capture_output=True, text=True, timeout=60, env={**os.environ, **env})


@kernel
@pytest.mark.parametrize("seat", ["opencode", "claude"])
def test_a_write_outside_the_tree_is_refused_and_says_what(world, seat):
    r = boxed(world / "build", f"echo x > '{world}/stray'", seat)
    assert r.returncode != 0 and f"{world}/stray: Operation not permitted" in r.stderr, r.stdout + r.stderr
    assert not (world / "stray").exists()


@kernel
@pytest.mark.parametrize("cmd", [
    "echo x > ../main/stray",                              # the main checkout
    "echo x > ../other/stray",                             # another lane's tree
    "ln -s .. up && echo x > up/stray",                    # a link that leads out
    "python3 -c \"open('../stray', 'w')\"",                # a child of a child
    "echo x > ../main/.git/hooks/stray",                   # runs later, outside the box
    "git config core.hooksPath /tmp",                      # the same, by a config line
    "echo x > ../main/.git/worktrees/other/stray",         # another lane's index and HEAD
    "/bin/launchctl list",                                 # a program that works for it outside
])
def test_the_ways_out(world, cmd):
    r = boxed(world / "build", cmd)
    assert r.returncode != 0, r.stdout + r.stderr
    assert not list(world.rglob("stray")), cmd


@kernel
@pytest.mark.parametrize("cmd", [
    "echo x > new && cat new",
    "f=$(mktemp) && echo x > $f && cat $f",
    "echo x > new && git add new && git -c user.name=t -c user.email=t@t commit -qm work && git log -1 --format=%s | grep work && echo x",
    "touch ~/.cache/.kipi-build-box-test && echo x",
])
def test_a_normal_build_still_works(world, cmd):
    r = boxed(world / "build", cmd)
    assert (r.returncode, r.stdout.split()[-1:]) == (0, ["x"]), r.stdout + r.stderr


@kernel
def test_a_build_about_the_door_itself_works_inside_its_box(world):
    r = boxed(world / "build", f"'{sys.executable}' '{BOX}' run --tree . --seat opencode -- /bin/bash -c 'echo in; echo x > ../stray'")
    assert r.stdout.split() == ["in"] and "Operation not permitted" in r.stderr, r.stdout + r.stderr
    assert not (world / "stray").exists()


@kernel
def test_only_a_box_that_closes_the_home_folder_counts_as_closed():
    """The first draft read "closed" with no box at all and started the build open."""
    ask = f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import build_box; print(build_box.already_closed())"
    home = os.path.realpath(os.path.expanduser("~"))
    for profile, want in ((None, "False"), ("(version 1)(allow default)(deny network-bind)", "False"),
                          (f'(version 1)(allow default)(deny file-write* (subpath "{home}"))', "True")):
        head = ["/usr/bin/sandbox-exec", "-p", profile] if profile else []
        r = subprocess.run([*head, sys.executable, "-c", ask], capture_output=True, text=True)
        assert r.stdout.strip() == want, (profile, r.stderr)


@pytest.mark.skipif(sys.platform != "darwin", reason="off the Mac there is no box and no fleet build")
@pytest.mark.skipif(build_box.already_closed(), reason="closed by the box around this test")
def test_no_box_no_build(world):
    r = boxed(world / "build", "echo ran", KIPI_SANDBOX_BIN="/usr/bin/false")
    assert (r.returncode, r.stdout) == (build_box.EXIT_NO_BOX, ""), r.stderr
    assert "no build without the box" in r.stderr


def rules(text, path):
    """What the profile says about a write at `path`: the last rule that names it wins, as in the kernel."""
    import re
    said = None
    for line in text.splitlines():
        if not line.startswith(("(allow file-write*", "(deny file-write*")):
            continue
        for p in re.findall(r'\(subpath "([^"]+)"\)', line):
            if path == p or path.startswith(p.rstrip("/") + "/"):
                said = line.split()[0][1:]
    return said


def test_claude_keeps_its_records_and_not_what_steers_a_later_run(tmp_path):
    text = build_box.profile(str(tmp_path), "claude", "t", home="/Users/x")
    for p in (".claude/projects/a.jsonl", ".claude-bots/sessions/1", ".config/kipi/linear-worker.log", ".local/state/kipi/a"):
        assert rules(text, "/Users/x/" + p) == "allow", p
    for p in (".claude/agents/sana.md", ".claude/settings.json", ".claude-routines/hooks/a", ".claude-bots/plugins/a",
              ".config/kipi/gate-locked/a", ".config/kipi/worktrees/ask-1/a", ".local/state/kipi/dispatch/a",
              "projects/chief/a", ".zshrc"):
        assert rules(text, "/Users/x/" + p) == "deny", p


def test_opencode_has_nothing_of_claude(tmp_path):
    text = build_box.profile(str(tmp_path), "opencode", "t", home="/Users/x")
    for p in (".claude/projects/a", ".config/kipi/linear-worker.log", ".config/opencode/plugin/claude-hook-bridge.ts"):
        assert rules(text, "/Users/x/" + p) == "deny", p
    assert rules(text, f"/private/tmp/claude-{os.getuid()}/a") == "deny"
    for p in (".local/share/opencode/opencode.db", ".claude/audit/a.log", ".config/kipi/rule-gate/state/a.pre"):
        assert rules(text, "/Users/x/" + p) == "allow", p


def test_a_tree_that_would_open_the_home_folder_is_no_tree(tmp_path):
    (tmp_path / "home/deep").mkdir(parents=True)
    for tree in ("home", "."):
        with pytest.raises(ValueError, match="holds the home folder"):
            build_box.profile(str(tmp_path / tree), "opencode", "t", home=str(tmp_path / "home"))
    with pytest.raises(ValueError, match="cannot quote"):
        build_box.profile(str(tmp_path / 'a"b'), "opencode", "t", home="/Users/x")


@pytest.fixture
def door(world, tmp_path):
    """fleet-run.sh with stand-ins: opencode runs $CMD in the shell the door gave it, codex prints its words."""
    oc, cx = tmp_path / "opencode", tmp_path / "codex"
    oc.write_text("#!/bin/bash\ntouch \"$TMPDIR/../../called\"\nsleep 3\n"
                  "sh=$(python3 -c 'import json,os; print(json.loads(os.environ[\"OPENCODE_CONFIG_CONTENT\"])[\"shell\"])')\n"
                  "printf '%s\\n' \"$@\" > \"$TMPDIR/../../argv\"\n\"$sh\" -c \"$CMD\"\necho built\n")
    cx.write_text("#!/bin/bash\nprintf '%s\\n' \"$@\"\n")
    oc.chmod(0o755), cx.chmod(0o755)
    env = {**os.environ, "KIPI_OPENCODE_BIN": str(oc), "KIPI_CODEX_BIN": str(cx), "TMPDIR": str(tmp_path),
           "KIPI_STATE_DIR": str(tmp_path / "state"), "KIPI_BEDROCK_PROBE": "[[ $1 == *ergo* ]]", "KIPI_DISPATCHED_ISSUE": "ASK-1"}

    def run(*args, **more):
        return subprocess.run(["bash", str(DOOR), *args], capture_output=True, text=True, timeout=120, env={**env, **more})
    run.tmp = tmp_path
    return run


BUILD = ("build", "--model", "bedrock:us.amazon.ergo-1.0", "--dir")


@kernel
def test_the_door_boxes_ergo_and_tells_builder_and_worker(door, world):
    r = door(*BUILD, str(world / "build"), "--", "the ticket", CMD=f"echo x > mine; echo x 2>/dev/null > '{world}/stray'")
    assert (world / "build/mine").exists() and not (world / "stray").exists(), r.stdout + r.stderr
    line = "BOX REFUSED a write outside the build's tree: "
    told = [ln for ln in r.stdout.splitlines() if line in ln and ln.endswith(f"{world}/stray")]
    final = [ln for ln in r.stdout.splitlines() if line in ln and "do not try another way" in ln]
    assert told and final, r.stdout + r.stderr
    log = (door.tmp / "state/fleet-run.log").read_text()
    assert "ASK-1 us.amazon.ergo-1.0: " + line in log and f"{world}/stray" in log, log
    assert "WHERE YOU CAN WRITE" in (door.tmp / "argv").read_text()
    left = subprocess.run(["ps", "-axo", "args="], capture_output=True, text=True).stdout
    assert str(door.tmp) not in left, "the reader of the kernel's log outlived the build"


@pytest.mark.skipif(sys.platform != "darwin" or build_box.already_closed(), reason="needs the box to be able to fail")
def test_the_door_starts_no_builder_without_a_box(door, world):
    r = door(*BUILD, str(world / "build"), "--", "the ticket", CMD="echo x > mine", KIPI_SANDBOX_BIN="/usr/bin/false")
    assert (r.returncode, r.stdout) == (75, "bedrock is unreachable\n"), r.stdout + r.stderr
    assert not (door.tmp / "called").exists()
    assert "no build without the box" in (door.tmp / "state/fleet-run.log").read_text()


def test_codex_builds_with_no_folder_of_the_user_config(door):
    roots = "sandbox_workspace_write.writable_roots=[]"
    assert roots in door("codex-exec", "--", "-s", "workspace-write", "p").stdout.splitlines()
    assert roots not in door("codex-exec", "--", "-s", "read-only", "p").stdout.splitlines()


def test_every_claude_build_of_the_worker_starts_in_the_box():
    lines = [ln for ln in (SCRIPTS / "linear-worker.sh").read_text().splitlines() if "$FLEET_CLAUDE -p" in ln and not ln.lstrip().startswith("#")]
    assert len(lines) == 2, lines
    for ln in lines:
        assert "$CLAUDE_BOX $FLEET_CLAUDE -p" in ln, ln

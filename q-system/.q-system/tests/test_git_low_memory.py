"""git-low-memory.sh (ASK-7562): `git grep` gets byte patterns, every other git call is untouched.

A stand-in git prints what reached it. Nothing here reads or writes the live shims folder.
"""
import json
import os
import random
import shutil
import subprocess
import sys

import pytest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
SHIM = os.path.join(SCRIPTS, "git-low-memory.sh")
FAKE = '#!/bin/sh\nprintf "%s|%s|" "${LC_CTYPE-none}" "${LC_ALL-none}"\nfor a in "$@"; do printf "<%s>" "$a"; done\nexit 7\n'


def put(path, text=None, src=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    shutil.copy(src, path) if src else open(path, "w").write(text)
    os.chmod(path, 0o755)
    return os.path.dirname(path)


@pytest.fixture
def world(tmp_path):
    shim = put(str(tmp_path / "shim" / "git"), src=SHIM)
    real = put(str(tmp_path / "real" / "git"), FAKE)

    def call(*args, path=None, **env):
        e = {"PATH": path or "%s:%s:/usr/bin:/bin" % (shim, real), "HOME": str(tmp_path), **env}
        return subprocess.run(["/bin/sh", "-c", 'exec git "$@"', "sh", *args], capture_output=True, text=True, env=e, timeout=20)
    call.shim, call.real, call.tmp = shim, real, tmp_path
    return call


def test_grep_gets_byte_patterns_and_its_words_unchanged(world):
    r = world("-C", "/a b", "grep", "-n", "-E", "x|y *", "--", "*.py", LC_CTYPE="en_US.UTF-8")
    assert (r.stdout, r.returncode) == ("C|none|<-C></a b><grep><-n><-E><x|y *><--><*.py>", 7)


def test_lc_all_would_win_so_it_is_set_too(world):
    assert world("grep", "x", LC_ALL="en_US.UTF-8").stdout == "C|C|<grep><x>"


@pytest.mark.parametrize("args", [("commit", "-m", "grepping"), ("log", "--grep=x"), ()])
def test_every_other_call_keeps_its_locale(world, args):
    out = world(*args, LC_CTYPE="en_US.UTF-8", LC_ALL="en_US.UTF-8").stdout
    assert out.startswith("en_US.UTF-8|en_US.UTF-8|")


def test_a_pattern_outside_ascii_keeps_its_locale(world):
    assert world("grep", "caf[é]", LC_CTYPE="en_US.UTF-8").stdout.startswith("en_US.UTF-8|")
    assert world("grep", "caf[é]", LC_ALL="en_US.UTF-8").stdout.startswith("none|en_US.UTF-8|")


def test_a_second_copy_on_path_does_not_loop(world):
    again = put(str(world.tmp / "again" / "git"), src=SHIM)
    r = world("--version", path="%s:%s:/usr/bin:/bin" % (world.shim, again))
    assert r.stdout.startswith("git version")


def test_git_called_from_git_still_goes_through(world):
    """A hook's git has another process id, so the pass mark of its parent does not count."""
    put(world.real + "/git", '#!/bin/sh\n[ "$1" = outer ] && exec sh -c "git grep x; true"\nprintf "%s" "${LC_CTYPE-none}"\n')
    assert world("outer").stdout == "C"


def test_the_real_git_finds_the_same_lines(world, tmp_path):
    repo = tmp_path / "repo"
    real = os.path.dirname(shutil.which("git", path="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"))
    path = "%s:%s:/usr/bin:/bin" % (world.shim, real)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a.txt").write_text("one two\nthr\u00e9e\nfour\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    r = world("-C", str(repo), "grep", "-n", "-E", "two|thr.*e$|FOUR", path=path)
    assert r.stdout == "a.txt:1:one two\na.txt:2:thr\u00e9e\n"


def install(tmp_path, dst):
    return subprocess.run(["/bin/bash", os.path.join(SCRIPTS, "install-git-low-memory.sh")], capture_output=True, text=True,
                          env=dict(os.environ, KIPI_GIT_LOW_MEMORY_DST=str(dst), HOME=str(tmp_path)), timeout=30)


def test_the_installer_puts_it_in_place_twice(tmp_path):
    dst = tmp_path / "bin" / "git"
    for _ in range(2):
        r = install(tmp_path, dst)
        assert r.returncode == 0, r.stderr
    assert dst.read_bytes() == open(SHIM, "rb").read() and os.access(dst, os.X_OK)


def test_the_installer_never_writes_over_another_git(tmp_path):
    dst = tmp_path / "git"
    dst.write_text(FAKE)
    assert install(tmp_path, dst).returncode == 1
    assert dst.read_text() == FAKE


def test_the_machine_copy_is_declared():
    row = [c for c in json.load(open(os.path.join(SCRIPTS, "..", "deployed-copies.json")))["copies"]
           if c["name"] == "git_low_memory"][0]
    assert row["dst"] == ".local/state/kipi/shims/git" and row["dst_env"] == "KIPI_GIT_LOW_MEMORY_DST"
    assert row["src"].endswith("/git-low-memory.sh") and row["installer"].endswith("/install-git-low-memory.sh")


HOOK = os.path.join(SCRIPTS, "..", "..", "..", "plugins", "kipi-core", "hooks", "git-low-memory-path.sh")


def test_a_session_gets_the_wrapper_and_two_starts_add_one_line(world, tmp_path):
    env_file = tmp_path / "env.sh"
    env_file.write_text("export OTHER=1\n")
    e = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "KIPI_SHIMS_DIR": world.shim, "CLAUDE_ENV_FILE": str(env_file)}
    for _ in range(2):
        assert subprocess.run(["/bin/sh", HOOK], env=e, timeout=20).returncode == 0
    assert len(env_file.read_text().splitlines()) == 2

    def which():
        return subprocess.run(["/bin/bash", "-c", '. "$1"; . "$1"; command -v git; echo "$PATH"', "x", str(env_file)],
                              env=e, capture_output=True, text=True, timeout=20).stdout.splitlines()
    assert which() == [world.shim + "/git", world.shim + ":/usr/bin:/bin"]
    os.remove(world.shim + "/git")
    assert which() == ["/usr/bin/git", "/usr/bin:/bin"], "a wrapper taken away leaves the plain git"


def test_the_hook_is_wired_and_a_start_without_an_env_file_is_quiet(tmp_path):
    hooks = json.load(open(os.path.join(os.path.dirname(HOOK), "hooks.json")))["hooks"]["SessionStart"]
    assert any("git-low-memory-path.sh" in h["command"] for g in hooks for h in g["hooks"])
    r = subprocess.run(["/bin/sh", HOOK], env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}, capture_output=True, timeout=20)
    assert (r.returncode, r.stdout, r.stderr) == (0, b"", b"")


@pytest.mark.parametrize("script", ["linear-worker.sh", "pr-review-agent.sh", "fleet-run.sh"])
def test_a_fleet_script_takes_the_wrapper_when_it_is_there(world, tmp_path, script):
    lines = [l for l in open(os.path.join(SCRIPTS, script)) if "kipi/shims/git" in l]
    assert len(lines) == 1

    def path():
        return subprocess.run(["/bin/bash", "-c", "set -uo pipefail\n" + lines[0] + 'echo "$PATH"'], capture_output=True, text=True,
                              env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}, timeout=20).stdout.strip()
    assert path() == "/usr/bin:/bin"
    put(str(tmp_path / ".local/state/kipi/shims/git"), src=SHIM)
    assert path() == str(tmp_path / ".local/state/kipi/shims") + ":/usr/bin:/bin"


def test_the_reader_with_its_own_path_gets_it_too():
    """bedrock_review.py gives its commands a fixed PATH."""
    text = open(os.path.join(SCRIPTS, "bedrock_review.py")).read()
    assert '"LC_CTYPE": "C"' in text


@pytest.mark.skipif(sys.platform != "darwin", reason="the memory is macOS's pattern library")
def test_the_memory_of_a_search_over_a_picture(world, tmp_path):
    """Measured with /usr/bin/time: the peak of the search, not of git's start."""
    repo = tmp_path / "pic"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    # Random bytes, as in a picture. Long lines, zeros and plain letters do not trigger it (measured).
    (repo / "p.bin").write_bytes(b"\0" + random.Random(1).getrandbits(8 * 3_000_000).to_bytes(3_000_000, "big"))
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    git = shutil.which("git", path="/opt/homebrew/bin:/usr/bin")

    def peak(first):
        r = subprocess.run(["/usr/bin/time", "-l", first, "-C", str(repo), "grep", "-E", "wordaaaa|wordbbbb|wordcccc|worddddd"],
                           capture_output=True, text=True, timeout=60,
                           env={"PATH": "%s:/usr/bin:/bin" % os.path.dirname(git), "HOME": str(tmp_path), "LC_CTYPE": "en_US.UTF-8"})
        return [int(l.split()[0]) for l in r.stderr.splitlines() if "peak memory footprint" in l][0] / 1e6
    with_it, without = peak(world.shim + "/git"), peak(git)
    assert with_it < 30 and without > 3 * with_it, "%.0f MB with the wrapper, %.0f MB without" % (with_it, without)

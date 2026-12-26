"""A shell test leaves no temp folder behind: own_tmp.py, mktemp-in-tmpdir.sh, and the list of
shell tests that still clean up after nobody (ASK-7444)."""
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system/.q-system/scripts"
OWN = SCRIPTS / "test/own_tmp.py"
FOLLOW = SCRIPTS / "mktemp-in-tmpdir.sh"
KNOWN = Path(__file__).with_name("shell-tests-without-cleanup.txt")
MAC = sys.platform == "darwin"


def env(tmp, **more):
    keep = {k: v for k, v in os.environ.items() if k not in ("BASH_ENV", "KIPI_OWN_TMP")}
    return {**keep, "TMPDIR": str(tmp), **more}


def left(tmp):
    return sorted(p.name for p in (tmp / "kipi-own").glob("*"))


# What a leaking test does: a folder, a file, a named folder, and one it cannot write in.
LEAK = ('d="$(mktemp -d)"; f="$(mktemp)"; n="$(mktemp -d -t named.XXXXXX)"; mkdir "$d/x"; echo 1 > "$d/x/y"; '
        'chmod 500 "$d/x"; printf "%s\\n" "$d" "$f" "$n"; ')


@pytest.mark.parametrize("end,rc", [("exit 0", 0), ("exit 3", 3)])
def test_the_folder_goes_when_the_command_ends(tmp_path, end, rc):
    r = subprocess.run([sys.executable, str(OWN), "bash", "-c", LEAK + end], env=env(tmp_path),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == rc, r.stderr
    made = r.stdout.split()
    assert len(made) == 3
    assert all("/kipi-own/run-" in m for m in made), made
    assert not any(os.path.exists(m) for m in made)
    assert left(tmp_path) == []


def started(tmp, body):
    p = subprocess.Popen([sys.executable, str(OWN), "bash", "-c", body], env=env(tmp),
                         stdout=subprocess.PIPE, text=True, start_new_session=True)
    assert p.stdout.readline().strip()  # its folder is there
    return p


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT, signal.SIGALRM])
def test_the_folder_goes_when_the_run_is_stopped(tmp_path, sig):
    p = started(tmp_path, LEAK + "exec sleep 60")
    assert left(tmp_path)
    p.send_signal(sig)
    assert p.wait(timeout=30) == 128 + signal.SIGTERM
    p.stdout.close()
    assert left(tmp_path) == []


def test_the_next_run_removes_what_a_killed_one_left_and_no_live_one(tmp_path):
    dead = started(tmp_path, LEAK + "exec sleep 60")
    live = started(tmp_path, LEAK + "exec sleep 60")
    try:
        os.killpg(dead.pid, signal.SIGKILL)
        dead.wait(timeout=30)
        assert len(left(tmp_path)) == 2
        subprocess.run([sys.executable, str(OWN), "true"], env=env(tmp_path), check=True, timeout=60)
        assert [n.split(".")[0] for n in left(tmp_path)] == ["run-%d" % live.pid]
    finally:
        live.terminate()
        live.wait(timeout=30)
        dead.stdout.close()
        live.stdout.close()


def test_the_one_line_gives_a_test_its_own_folder_even_under_another_run(tmp_path):
    t = tmp_path / "test-x.sh"
    t.write_text('set -euo pipefail\n[ "${KIPI_OWN_TMP:-}" = "$PPID" ] || exec python3 "%s" "$BASH" "$0" "$@"\n'
                 'echo "$TMPDIR|$1"; [ "${2:-}" = in ] || bash "$0" inner in\n' % OWN)
    r = subprocess.run(["bash", str(t), "outer"], env=env(tmp_path), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    (outer, a), (inner, b) = [ln.split("|") for ln in r.stdout.split()]
    assert (a, b) == ("outer", "inner")
    assert inner.startswith(outer + "/kipi-own/run-")
    assert left(tmp_path) == []


@pytest.mark.skipif(not MAC, reason="only the mktemp of macOS ignores TMPDIR")
def test_mktemp_follows_tmpdir_and_leaves_a_named_path_alone(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    r = subprocess.run(["bash", "-c", 'set -eu; mktemp -d; mktemp; mktemp -dt a; mktemp "%s/k.XXXX"; '
                        'mktemp -d "%s/j.XXXX"' % (other, other)],
                       env=env(tmp_path, BASH_ENV=str(FOLLOW)), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    parents = [str(Path(p).parent) for p in r.stdout.split()]
    assert parents == [str(tmp_path)] * 3 + [str(other)] * 2
    made = [Path(p) for p in r.stdout.split()]
    assert [(p.name.split(".")[0], p.is_dir()) for p in made] == [
        ("tmp", True), ("tmp", False), ("a", True), ("k", False), ("j", True)]


@pytest.mark.skipif(not MAC, reason="only the mktemp of macOS ignores TMPDIR")
def test_a_test_can_link_mktemp_by_its_path_or_bring_its_own(tmp_path):
    """As a shell function it had no path, so `ln -s "$(command -v mktemp)"` linked a file to itself."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "own").mkdir()
    (tmp_path / "own/mktemp").write_text("#!/bin/sh\necho its own\n")
    (tmp_path / "own/mktemp").chmod(0o755)
    r = subprocess.run(["bash", "-c", 'set -eu; ln -s "$(command -v mktemp)" "$1/bin/mktemp"; "$1/bin/mktemp" -d; '
                        'PATH="$1/own:$PATH" bash -c "mktemp -d"', "x", str(tmp_path)],
                       env=env(tmp_path, BASH_ENV=str(FOLLOW)), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    made, own = r.stdout.splitlines()
    assert (str(Path(made).parent), own) == (str(tmp_path), "its own")


def without_cleanup(text):
    """Does this shell test call mktemp with nothing that removes what it made?"""
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    if not re.search(r"\bmktemp\b", code) or re.search(r"\bown_tmp\.py\b", code):
        return False
    traps = re.findall(r"^\s*trap\s+(.+?)\s+(?:EXIT|0)\b", code, re.M)
    return not any(re.search(r"\brm\b|rmtree|-delete|clean", t) for t in traps)


def test_the_check_tells_a_test_that_cleans_up_from_one_that_does_not():
    assert without_cleanup('d="$(mktemp -d)"\n')
    assert without_cleanup('# own_tmp.py\nd="$(mktemp -d)"\ntrap "echo bye" EXIT\n')
    assert not without_cleanup("echo no temp folder\n")
    assert not without_cleanup('d="$(mktemp -d)"; \ntrap \'rm -rf "$d"\' EXIT\n')
    assert not without_cleanup('exec python3 own_tmp.py "$BASH" "$0"\nd="$(mktemp -d)"\n')


def test_no_new_shell_test_leaves_its_folder():
    """The list only gets shorter: a new test is not added to it, and a mended one leaves it."""
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "*.sh"], capture_output=True, text=True,
                           check=True).stdout.split()
    found = {f for f in files if Path(f).name.startswith(("test-", "test_"))
             and (ROOT / f).is_file() and without_cleanup((ROOT / f).read_text(errors="replace"))}
    known = set(KNOWN.read_text().split())
    assert not found - known, (
        "these shell tests call mktemp and remove nothing. Put the one line from own_tmp.py's header "
        "before the first mktemp: %s" % sorted(found - known))
    assert not known - found, "mended or gone, so take them off %s: %s" % (KNOWN.name, sorted(known - found))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))

"""ASK-7854: a true `grep -q` match must not read as "not found" under pipefail.

The two reproducers cut the REAL check out of the real file and run it on an input
bigger than the pipe buffer, where the old pipeline fails every time instead of
2 runs in 300. PIPEFAIL_REPRO_ROOT points them at another tree (origin/main: red).
"""
import os
import pathlib
import re
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
REPRO = pathlib.Path(os.environ.get("PIPEFAIL_REPRO_ROOT", ROOT))
LINT = ROOT / "q-system/.q-system/scripts/pipefail-grep-lint.py"
BIG = 'PADDING="$(printf \'x%.0s\\n\' $(seq 1 100000))"\n'


def bash(script):
    return subprocess.run(["bash", "-c", "set -euo pipefail\n" + script],
                          capture_output=True, text=True, timeout=60)


def test_updater_leak_verdict_check_does_not_false_abort():
    text = (REPRO / "kipi-update.sh").read_text()
    block = re.search(r'^if ![^\n]*\^propagation leak gate: "[^\n]*\n.*?^fi$', text,
                      re.M | re.S).group(0)
    got = bash(BIG + 'LEAK_OUT="propagation leak gate: clean\n$PADDING"\n' + block + "\necho REACHED")
    assert "REACHED" in got.stdout and "ABORT" not in got.stdout, got.stdout[:400] + got.stderr[:400]


def test_update_safety_model_check_does_not_miss_a_printed_model():
    text = (REPRO / "q-system/.q-system/scripts/test/test-kipi-update-safety.sh").read_text()
    check = re.search(r'^[^\n]*Changes vs skeleton[^\n]*\n[^\n]*dangling skeleton plugin[^\n]*$',
                      text, re.M).group(0)
    got = bash('fail() { echo "FAIL"; exit 1; }\n' + BIG
               + 'OUT8="=== final state ===\n$PADDING"\n' + check + "\necho REACHED")
    assert "REACHED" in got.stdout, got.stdout[:200] + got.stderr[:400]


def repo(tmp_path, files):
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    return tmp_path


def git(where, *args):
    subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "core.hooksPath=/dev/null", *args], check=True, capture_output=True)


def lint(where, *args, script=LINT):
    return subprocess.run([sys.executable, str(script), "--repo-root", str(where), *args],
                          capture_output=True, text=True, timeout=60)


RACY = {
    "plain": 'echo "$OUT" | grep -q x',
    "negated": 'if ! printf \'%s\' "$OUT" | grep -qiE "a|b"; then :; fi',
    "split flags": 'printf \'%s\\n\' "$OUT" | grep -F -q x',
    "continued": 'echo "$OUT" |\n  grep -q x',
    "locale prefix": 'echo "$OUT" | LC_ALL=C grep -q x',
    "full path, both streams": 'echo "$OUT" |& /usr/bin/grep -q x',
    "flag with a value": 'echo "$OUT" | grep -qm1 x',
    "after a # that is no comment": 'echo "a # b" "${X#y}"; echo "$OUT" | grep -q x',
    "inside $( )": 'N="$(echo "$OUT" | grep -q x && echo yes)"',
    "grep -m": 'D="$(printf \'%s\\n\' "$OUT" | grep -m1 x | cut -c1-9)"',
    "awk exit": 'F="$(printf \'%s\\n\' "$OUT" | awk \'NF {print; exit}\')"',
    "awk exit, a program of many lines": 'printf \'%s\\n\' "$OUT" |\n  awk -v k="$K" \'\n    $1 == k { print $3; exit }\n  \'',
    "awk exit after a pattern with END in it": 'echo "$OUT" | awk \'/DIFF_END x/ && c { exit } c { print }\'',
    "awk exit before END": 'echo "$OUT" | awk \'/x/ {exit 1} END {print n}\'',
    "git archive into tar": 'git -C "$D/x y" archive HEAD -- q-system/ 2>/dev/null | tar -x -C "$T"',
    "tar into tar": '(cd "$D" && tar -cf - .) | tar -xf - -C "$T"',
    "git archive, continued": 'git archive --format=tar HEAD \\\n  | /usr/bin/tar -xf - -C "$T"',
}
SAFE = {
    "here-string": 'grep -q x <<<"$OUT"',
    "awk here-string": 'F="$(awk \'NF {print; exit}\' <<<"$OUT")"',
    "awk that reads it all": 'echo "$OUT" | awk \'{n++} END {exit n!=140}\'',
    "awk with exit in a comment": 'echo "$OUT" | awk \'{print} # no exit here\n\'',
    "archive through a file": 'git archive -o "$T.tar" HEAD && tar -xf "$T.tar" -C "$T"',
    "archive to a reader of everything": 'git archive HEAD | wc -c',
    "tar in a comment": 'X=1  # was: git archive HEAD | tar -x',
    "or, then tar": 'test -f x || tar -xf y',
    "reads all input": 'echo "$OUT" | grep -c x',
    "or, not a pipe": 'echo "$OUT" || grep -q x file',
    "q is the pattern": 'echo "$OUT" | grep -eq',
    "comment": '# echo "$OUT" | grep -q x',
    "comment after code": 'X=1  # was: echo "$OUT" | grep -q x',
    "quoted pipe": 'echo "a | grep -q x"',
    "echo inside bash -c": "bash -c 'echo \"$X\"' _ a\necho done\nls | grep -q x",
}


@pytest.mark.parametrize("line", RACY.values(), ids=RACY.keys())
def test_a_new_racy_line_is_refused(tmp_path, line):
    got = lint(repo(tmp_path, {"a.sh": "set -euo pipefail\n" + line + "\n"}))
    assert got.returncode == 1 and "a.sh" in got.stderr, got.stdout + got.stderr


@pytest.mark.parametrize("line", SAFE.values(), ids=SAFE.keys())
def test_a_safe_line_passes(tmp_path, line):
    got = lint(repo(tmp_path, {"a.sh": "set -euo pipefail\n" + line + "\n"}))
    assert got.returncode == 0, got.stderr


def test_without_pipefail_passes_but_a_sourced_library_is_covered(tmp_path):
    body = 'f() { echo "$1" | grep -q x; }\n'
    assert lint(repo(tmp_path, {"lib.sh": body})).returncode == 0
    for run in ('set -o pipefail\nLIB="$D/lib.sh"\n. "$LIB"\n',
                'set -o pipefail\n. "$(dirname "$0")/lib.sh"\n',
                'set -o pipefail\nif ! . "$D/lib.sh"; then exit 1; fi\n',
                '[ -n "$X" ] && set -o pipefail\nsource "$(cd "$(dirname "$0")" && pwd)/lib.sh"\n'):
        (tmp_path / "run.sh").write_text(run)
        git(tmp_path, "add", "-A")
        assert lint(tmp_path).returncode == 1, run


def test_baseline_holds_old_lines_and_may_only_shrink(tmp_path):
    (tmp_path / "q-system/.q-system").mkdir(parents=True)
    script = "set -o pipefail\n" + RACY["plain"] + "\n"
    repo(tmp_path, {"a.sh": script})
    assert lint(tmp_path, "--write-baseline").returncode == 0
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    assert lint(tmp_path, "--base", "HEAD").returncode == 0
    (tmp_path / "a.sh").write_text(script + RACY["plain"] + "\n")  # the same text twice
    assert lint(tmp_path).returncode == 1
    assert lint(tmp_path, "--write-baseline").returncode == 0
    grown = lint(tmp_path, "--base", "HEAD")
    assert grown.returncode == 1 and "may only shrink" in grown.stderr
    assert lint(tmp_path, "--base", "no-such-ref").returncode == 2


def test_ci_step_passes_a_branch_cut_before_main_shrank_the_baseline(tmp_path):
    """Runs the real step from verify.yml. The branch touches only a readme."""
    step = (ROOT / ".github/workflows/verify.yml").read_text().split(
        "- name: no new grep -q pipe under pipefail (ASK-7854)")[1]
    script = step.split("run: |\n")[1].split("        env:")[0]
    racy = "set -o pipefail\n" + RACY["plain"] + "\n"
    repo(tmp_path, {"a.sh": racy, "readme": "1\n"})
    copy = tmp_path / "q-system/.q-system/scripts/pipefail-grep-lint.py"
    copy.parent.mkdir(parents=True)
    copy.write_text(LINT.read_text())

    def commit(name):
        git(tmp_path, "add", "-A")
        git(tmp_path, "commit", "-qm", name)

    def ci():
        env = dict(os.environ, EVENT="pull_request", BASE_REF="main", PUSH_BEFORE="")
        return subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=60)

    assert lint(tmp_path, "--write-baseline").returncode == 0
    commit("base")
    git(tmp_path, "branch", "pr")
    (tmp_path / "a.sh").write_text("set -o pipefail\n")
    assert lint(tmp_path, "--write-baseline").returncode == 0
    commit("main shrinks the baseline")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(tmp_path, "checkout", "-q", "pr")
    (tmp_path / "readme").write_text("2\n")
    commit("readme")
    assert ci().returncode == 0, ci().stderr
    (tmp_path / "a.sh").write_text(racy + "echo more | grep -q y\n")
    commit("a new racy line")
    assert ci().returncode == 1


def test_a_fixed_line_cannot_come_back_through_its_old_baseline_entry(tmp_path):
    (tmp_path / "q-system/.q-system").mkdir(parents=True)
    script = "set -o pipefail\n" + RACY["plain"] + "\n"
    repo(tmp_path, {"a.sh": script})
    assert lint(tmp_path, "--write-baseline").returncode == 0
    (tmp_path / "a.sh").write_text("set -o pipefail\n")  # fixed, the baseline left behind
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    assert "run --write-baseline" in lint(tmp_path, "--base", "HEAD").stdout
    (tmp_path / "a.sh").write_text(script)
    back = lint(tmp_path, "--base", "HEAD")
    assert back.returncode == 1 and "new since HEAD" in back.stderr


def test_mutant_that_drops_the_quiet_test_lets_the_line_through(tmp_path):
    source = LINT.read_text()
    broken = source.replace("if quiet(args) or stops_at_count(args):", "if False:")
    assert broken != source
    mutant = tmp_path / "mutant.py"
    mutant.write_text(broken)
    target = repo(tmp_path / "r", {"a.sh": "set -o pipefail\n" + RACY["plain"] + "\n"})
    assert lint(target).returncode == 1
    assert lint(target, script=mutant).returncode == 0


@pytest.mark.parametrize("before", [
    'echo "$OUT" | grep -q "a"',
    'printf \'%s\' "$OUT" | grep -qE "^a" && echo y',
    'if ! printf \'%s\\n\' "$OUT" | grep -qxF -- "a"; then echo n; fi',
    'echo "$OUT" | grep -qv "a" 2>/dev/null || echo n',
    'run() { eval "$1" && echo y || echo n; }; run \'echo "$OUT" | grep -q "a"\'',
])
def test_fix_keeps_the_meaning(tmp_path, before):
    target = repo(tmp_path, {"a.sh": "set -o pipefail\n" + before + "\necho rc=$?\n"})
    run = lambda value: subprocess.run(["bash", str(target / "a.sh")], capture_output=True, text=True,
                                       env={**os.environ, "OUT": value}, timeout=20).stdout
    # One known difference, left out on purpose: a value that IS an echo option
    # ("-n", "-e") was swallowed by `echo "$v"` and the here-string keeps it.
    values = ["a", "b", "", "b\na", "a\n", "-n a", "x a\\tb"]
    expected = [run(v) for v in values]
    assert lint(target, "--fix").returncode == 0
    assert "<<<" in (target / "a.sh").read_text(), "nothing was rewritten"
    assert [run(v) for v in values] == expected


def test_this_repo_has_no_line_outside_the_baseline():
    got = lint(ROOT)
    assert got.returncode == 0, got.stderr

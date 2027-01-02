#!/usr/bin/env python3
"""Tests for py39_load_gate.py (ASK-4230).

The gate's whole job is to turn the PR #668 class red before it merges, so the
first test here is the fixture from the issue: an unquoted `-> str | None` in
linear-sync.py. The second is the negative self-test the DoR asks for: an empty
file list must FAIL, because an empty list is a broken collector and a gate that
checks nothing passes everything.
"""

import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
GATE = ROOT / "q-system" / ".q-system" / "scripts" / "py39_load_gate.py"


def _version_of(candidate):
    try:
        out = subprocess.run(
            [candidate, "-c", "import sys;print('%d.%d' % sys.version_info[:2])"],
            capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def find_py39():
    """A real 3.9 interpreter, or None."""
    for cand in ("python3.9", "/usr/bin/python3", "python3", sys.executable):
        if _version_of(cand) == "3.9":
            return cand
    return None


PY39 = find_py39()

# WHY A SKIP IS ALLOWED HERE, given dc-25's scar (a browser-less design-chain
# test called skipTest, the file exited 0, and the capability gate read green
# over tests that never ran).
#
# The skip is not the only coverage. The `py39-load` job in validate.yml is a
# separate check that runs this gate against every collected file inside a
# python:3.9-bookworm container, and it is the thing that actually protects main.
# These cases are the developer-local and macOS version of that run.
#
# Measured 2026-11-09 on run 42732357797: verify.yml's runner has NO 3.9, so a
# fail-loud find_py39() turned `verify` red for an environment reason while
# `py39-load` was green. That is the wrong signal on the wrong check.
#
# What keeps the skip honest is test_the_py39_ci_job_still_exists below, which
# runs UNCONDITIONALLY. Delete the CI job and this suite goes red, so the skip
# can never be the whole story.
_needs_py39 = pytest.mark.skipif(
    PY39 is None,
    reason="no Python 3.9 on this runner; the py39-load job in validate.yml "
           "runs the gate under 3.9 and test_the_py39_ci_job_still_exists "
           "proves that job is still wired",
)


def requires_py39(test):
    # py39-load is not a REQUIRED check, so the commit keeps running these (ASK-7719).
    return pytest.mark.mac_only(_needs_py39(test))


@pytest.fixture(scope="module")
def gate():
    sys.path.insert(0, str(GATE.parent))
    import importlib.util
    spec = importlib.util.spec_from_file_location("py39_load_gate", GATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def collected(gate):
    files, plists, seeds = gate.collect(str(ROOT))
    return files, plists, seeds


# ---------------------------------------------------------------- the fixture

UNQUOTED = textwrap.dedent(
    """
    class Thing:
        def refusal(self) -> str | None:
            return None
    """
)

QUOTED = textwrap.dedent(
    """
    class Thing:
        def refusal(self) -> "str | None":
            return None
    """
)


@requires_py39
def test_the_pr668_annotation_fails_the_load(gate, tmp_path):
    target = tmp_path / "fixture.py"
    target.write_text(UNQUOTED)
    ok, detail = gate.load_one(PY39, str(tmp_path), "fixture.py", 60)
    assert not ok, "an unquoted PEP 604 union loaded under 3.9; the gate is blind"
    assert "unsupported operand type" in detail
    assert gate.blame_line(detail, "fixture.py") == "fixture.py:3"


def test_the_quoted_annotation_loads(gate, tmp_path):
    """Interpreter-independent: a quoted annotation loads everywhere."""
    (tmp_path / "fixture.py").write_text(QUOTED)
    ok, detail = gate.load_one(sys.executable, str(tmp_path), "fixture.py", 60)
    assert ok, detail


@requires_py39
def test_py_compile_alone_would_not_have_caught_it(tmp_path):
    """Why this gate LOADS instead of compiling.

    If py_compile caught the class, the gate could be a syntax check and skip
    every side effect. It does not: `str | None` is legal 3.9 syntax and the
    TypeError comes from evaluating it. This test is the receipt for that
    design decision, so nobody simplifies the gate back into a compile.
    """
    target = tmp_path / "fixture.py"
    target.write_text(UNQUOTED)
    compiled = subprocess.run(
        [PY39, "-m", "py_compile", str(target)],
        capture_output=True, text=True, cwd=str(tmp_path),
    )
    assert compiled.returncode == 0, (
        "py_compile rejected the fixture; the premise of this gate changed"
    )


def test_main_exits_mid_import_is_not_run(gate, tmp_path):
    """A script's main() must not run during the probe. Interpreter-independent."""
    (tmp_path / "fixture.py").write_text(textwrap.dedent(
        """
        import sys
        def main():
            raise SystemExit(9)
        if __name__ == "__main__":
            main()
        """
    ))
    ok, detail = gate.load_one(sys.executable, str(tmp_path), "fixture.py", 60)
    assert ok, detail


@requires_py39
def test_a_dataclass_loads_under_the_probe(gate, tmp_path):
    """The sentinel module is registered in sys.modules.

    Measured 2026-11-09: without the registration, @dataclass on 3.9 resolves a
    field type through sys.modules.get(cls.__module__), gets None, and three
    healthy scripts failed with AttributeError. 3.9-gated because 3.10+
    dataclasses no longer take that path, so the regression is invisible there.
    """
    (tmp_path / "fixture.py").write_text(textwrap.dedent(
        """
        from dataclasses import dataclass
        @dataclass
        class Row:
            name: str
            count: int = 0
        """
    ))
    ok, detail = gate.load_one(PY39, str(tmp_path), "fixture.py", 60)
    assert ok, detail


# -------------------------------------------------------- the negative self-test

def test_an_empty_file_list_fails_the_gate(gate, monkeypatch, capsys):
    """The DoR's negative self-test: a broken list cannot read green."""
    monkeypatch.setattr(gate, "collect", lambda root: ([], [], []))
    rc = gate.main(["--repo-root", str(ROOT), "--python", "python3"])
    assert rc == 2, "an empty list passed; the gate would pass every PR"
    err = capsys.readouterr().err
    assert "collected 0 files" in err


# ------------------------------------------------------------------ collection

def test_the_list_is_not_empty_and_names_the_shared_module(collected):
    files, plists, seeds = collected
    assert plists, "no com.kipi.*.plist found; the collector lost its authority"
    assert files
    assert "q-system/.q-system/scripts/linear-sync.py" in files, (
        "linear-sync.py is the module PR #668 broke; the DoR names it explicitly"
    )


def test_every_plist_named_python_file_is_in_the_list(collected):
    """The seeds the plists name directly are all checked."""
    files, plists, seeds = collected
    direct = [s for s in seeds if s.endswith(".py")]
    assert direct, "no plist named a .py file; the placeholder stripping broke"
    missing = [s for s in direct
               if s not in files
               and not re.search(r"(^|/)(tests?)/|(^|/)test[_-]", s)]
    assert not missing, missing


def test_test_files_and_package_members_are_excluded(collected):
    files, _, _ = collected
    assert not [f for f in files if re.search(r"(^|/)test[_-]", os.path.basename(f))], (
        "a pytest file is in the list; launchd runs none, and they fail on "
        "import pytest under /usr/bin/python3"
    )
    assert not [f for f in files if f.startswith("plugins/kipi-core/voiceloop/")], (
        "a package member is in the list; exec'ing one standalone breaks its "
        "relative imports, which is a probe artifact, not a 3.9 defect"
    )


@requires_py39
def test_the_whole_gate_is_green_on_this_tree():
    """The gate must pass on its own population.

    A gate that is red the day it lands gets switched off, and then it protects
    nothing. This is the pass half of the red/green pair; the red half is
    test_the_pr668_annotation_fails_the_load above.
    """
    proc = subprocess.run(
        [sys.executable, str(GATE), "--repo-root", str(ROOT), "--python", PY39],
        capture_output=True, text=True, cwd=str(ROOT), timeout=900,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


# ------------------------------------------------- what earns the skips above

def test_the_py39_ci_job_still_exists():
    """UNCONDITIONAL. This is why a skip above is not a silent pass.

    Every @requires_py39 case says, in its skip reason, that the py39-load job
    covers it. That claim has to be checkable, or the skip is the dc-25 scar
    wearing a longer explanation. If the job is deleted, renamed, or stops
    running the gate under 3.9, this test goes red on every runner.
    """
    wf = (ROOT / ".github" / "workflows" / "validate.yml").read_text()
    assert re.search(r"^  py39-load:$", wf, re.M), (
        "the py39-load job is gone from validate.yml; every @requires_py39 skip "
        "in this file now covers nothing"
    )
    assert "py39_load_gate.py" in wf, "py39-load no longer runs the gate"
    assert "python:3.9" in wf, (
        "py39-load no longer pins a 3.9 interpreter, so it could pass on 3.12 "
        "where the PR #668 annotation is legal"
    )


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))

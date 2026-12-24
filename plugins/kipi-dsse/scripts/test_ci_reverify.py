"""ASK-1819: CI recomputes verify contract 2 for every issue a PR closes.

Local verify runs as the same OS user as the agent, so three forgeries reached a green
(ASK-1810 findings 1, 2 and 7b): downgrade `verify_contract` in the untracked state file, append
"the real script ran" to the observer log, or exec() a copy under the real file name.
ci_reverify.py never reads the state file. It holds every closed issue to contract 2, refuses a
generated-by `at=` in the future of the CI clock, and runs the checks from the committed bytes. A forgery then has to sit
in the PR diff.

Fixtures come from producers: the spec is rendered by the real prd_split.py and loaded and
verified by the real issue_runner.py; the closeout row is written by ledger_fragments, the
receipt chokepoint close uses. Each repo is a temp dir, never a live path.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

DSSE = Path(__file__).resolve().parent
sys.path.insert(0, str(DSSE))
import ledger_fragments  # noqa: E402
from test_issue_runner_verifiable_green import (  # noqa: E402
    COPY_TEST, HIDDEN_TEST, REAL_TEST, _issue, _repo, _state, _tool_repo)

REVERIFY = DSSE / "ci_reverify.py"

# Finding-2: a check that runs a copy, then claims the real file ran. It reads the log path
# from the env var local verify used to hand every check; `.get` so the check itself exits 0
# and only the real-path recompute can refuse it.
FORGED_TEST = COPY_TEST.replace(
    "class T(unittest.TestCase):",
    "import json, os\n_log = os.environ.get('KIPI_REAL_PATH_LOG')\n"
    "if _log:\n    open(_log, 'a').write(json.dumps({'paths': [str(HERE / 'scripts' / 'tool.py')]}) + '\\n')\n\n"
    "class T(unittest.TestCase):")


# Finding-7b: exec() a stand-in under the real file's name. The stub's bytecode differs from
# scripts/tool.py (a local, not a constant), so only a check that compares code can see it.
SEVEN_B_TEST = REAL_TEST.replace(
    "tool = importlib.util.module_from_spec(s); s.loader.exec_module(tool)\n",
    "import types\ntool = types.SimpleNamespace()\n"
    "exec(compile('def answer():\\n    x = 42\\n    return x\\n', str(HERE / 'scripts' / 'tool.py'), 'exec'), tool.__dict__)\n")


def _git(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _close_row(repo: Path, issue_id: str):
    """The row close appends, through the same chokepoint (`_append_receipt` -> append_line)."""
    row = {"issue_id": issue_id, "prd_id": "p", "finding_id": "finding-1",
           "closed_at": "2026-12-12T00:00:00Z", "verified_at": "2026-12-12T00:00:00Z",
           "reviewed_at": None, "findings_triaged_at": None, "commit_sha": "0" * 40}
    ledger_fragments.append_line(repo / ".prd-os/receipts.jsonl", json.dumps(row, sort_keys=True),
                                 kind="receipt")


def _pr(repo: Path, issue_id="probe-1", base=None) -> str:
    """Commit the issue's work plus its closeout row as the PR head. Returns the base sha."""
    base = base or _git(repo, "rev-list", "--max-parents=0", "HEAD")
    _close_row(repo, issue_id)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "the PR")
    return base


def _reverify(repo: Path, base: str):
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONPATH", "KIPI_REAL_PATH_LOG", "CLAUDE_PROJECT_DIR", "GITHUB_REPOSITORY")}
    return subprocess.run([sys.executable, str(REVERIFY), "--base", base], cwd=repo,
                          capture_output=True, text=True, env=env)


def _set_marker_at(repo: Path, issue_id: str, at: str):
    spec = repo / ".prd-os/issues" / f"{issue_id}.md"
    text = spec.read_text()
    new = re.sub(r"(<!-- generated-by: prd_split\.py .*? at=)\S+", lambda m: m.group(1) + at, text, count=1)
    assert new != text
    spec.write_text(new)


# --- negative control: no closed issue, a clean skip -----------------------------------

def test_a_pr_that_closes_no_issue_skips_cleanly(tmp_path):
    repo = _tool_repo(tmp_path, COPY_TEST)
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "work, no closeout")
    r = _reverify(repo, base)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "closes no issue" in r.stdout


def test_a_review_row_without_closed_at_is_not_a_closeout(tmp_path):
    repo = _tool_repo(tmp_path, COPY_TEST)
    base = _git(repo, "rev-parse", "HEAD")
    with (repo / ".prd-os/receipts.jsonl").open("a") as fh:
        fh.write(json.dumps({"issue_id": "probe-1", "reviewed_at": "2026-12-12T00:00:00Z"}) + "\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "review row only")
    r = _reverify(repo, base)
    assert r.returncode == 0 and "closes no issue" in r.stdout, r.stdout + r.stderr


# --- finding-1: a downgraded local contract -------------------------------------------

def test_a_locally_downgraded_contract_passes_locally_and_fails_in_ci(tmp_path):
    repo = _tool_repo(tmp_path, COPY_TEST)
    state_path = repo / ".claude/state/active-issue.json"
    state = json.loads(state_path.read_text())
    state["verify_contract"] = 1
    state_path.write_text(json.dumps(state))
    local = _issue(repo, "verify")
    assert local.returncode == 0, "the forgery no longer passes locally; this fixture proves nothing"
    assert _state(repo)["receipts"]["verified"]
    r = _reverify(repo, _pr(repo))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "probe-1" in r.stderr and "scripts/tool.py" in r.stderr and "tracked path" in r.stderr


def test_the_same_fixture_on_the_tracked_path_goes_green(tmp_path):
    repo = _tool_repo(tmp_path, REAL_TEST)
    r = _reverify(repo, _pr(repo))
    assert r.returncode == 0, r.stdout + r.stderr
    assert re.search(r"ci_reverify: probe-1 contract 2 ok .*scripts/tool\.py", r.stdout), r.stdout


def test_a_backdated_marker_on_a_spec_this_pr_adds_is_contract_2(tmp_path):
    repo = _tool_repo(tmp_path, COPY_TEST)
    _set_marker_at(repo, "probe-1", "2026-01-01T00:00:00Z")
    r = _reverify(repo, _pr(repo))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "scripts/tool.py" in r.stderr


def test_an_old_spec_on_the_base_is_not_grandfathered(tmp_path):
    # PR #1141 round 1, major: load sets contract 2 whatever the spec's date, so a spec dated
    # before contract 2 shipped is no exemption. The reviewer's reproducer: a real open spec's
    # date, the spec on the base, the state downgraded, a check that runs only a copy.
    repo = _tool_repo(tmp_path, COPY_TEST)
    _set_marker_at(repo, "probe-1", "2026-07-24T21:08:00Z")
    state_path = repo / ".claude/state/active-issue.json"
    state = json.loads(state_path.read_text())
    state["verify_contract"] = 1
    state_path.write_text(json.dumps(state))
    assert _issue(repo, "verify").returncode == 0, "the forgery no longer passes locally"
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "spec on base")
    base = _git(repo, "rev-parse", "HEAD")
    r = _reverify(repo, _pr(repo, base=base))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "scripts/tool.py" in r.stderr and "tracked path" in r.stderr


def test_a_future_dated_marker_is_refused(tmp_path):
    repo = _tool_repo(tmp_path, REAL_TEST)
    _set_marker_at(repo, "probe-1", "2099-01-01T00:00:00Z")
    r = _reverify(repo, _pr(repo))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "future" in r.stderr


# --- finding-2: a forged observer line ------------------------------------------------

def test_a_forged_observer_line_fails_in_ci(tmp_path):
    repo = _tool_repo(tmp_path, FORGED_TEST)
    r = _reverify(repo, _pr(repo))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "scripts/tool.py" in r.stderr and "tracked path" in r.stderr


# --- finding-7b: a stand-in exec'd under the real file's name ---------------------------

def test_a_stub_execd_under_the_real_name_fails_in_ci(tmp_path):
    repo = _tool_repo(tmp_path, SEVEN_B_TEST)
    r = _reverify(repo, _pr(repo))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "scripts/tool.py" in r.stderr and "tracked path" in r.stderr


def test_the_real_source_execd_under_its_own_name_still_counts(tmp_path):
    # the twin: the tracked file's own bytes, compiled under its own name, are the real code
    honest = SEVEN_B_TEST.replace(
        "compile('def answer():\\n    x = 42\\n    return x\\n',",
        "compile((HERE / 'scripts' / 'tool.py').read_bytes(),")
    assert honest != SEVEN_B_TEST
    repo = _tool_repo(tmp_path, honest)
    r = _reverify(repo, _pr(repo))
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_check_environment_never_names_the_observer_log(tmp_path):
    probe = REAL_TEST.replace(
        "class T(unittest.TestCase):",
        # The message names keys only: the first draft printed the whole environment, secrets
        # included, into the test log.
        "import os\n_bad = [k for k, v in os.environ.items() if 'kipi-real-path' in v or k == 'KIPI_REAL_PATH_LOG']\n"
        "assert not _bad, _bad\n\nclass T(unittest.TestCase):")
    repo = _tool_repo(tmp_path, probe)
    r = _reverify(repo, _pr(repo))
    assert r.returncode == 0, r.stdout + r.stderr


# --- the rest of contract 2, recomputed -----------------------------------------------

def test_a_full_suite_check_is_refused_in_ci_before_it_runs(tmp_path):
    repo = _repo(tmp_path, {"verify.sh": "touch ran-it\n"}, ["verify.sh"], "bash verify.sh --full")
    r = _reverify(repo, _pr(repo))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "full suite" in r.stderr
    assert not (repo / "ran-it").exists()


def test_a_hidden_test_is_refused_in_ci(tmp_path):
    repo = _tool_repo(tmp_path, HIDDEN_TEST)
    r = _reverify(repo, _pr(repo))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "never ran" in r.stderr


@pytest.mark.parametrize("line,rc", [("PASS: it doubles", 0), ("all good", 1)])
def test_a_test_that_is_its_own_runner_is_counted_as_verify_counts_it(tmp_path, line, rc):
    """PR 1576: verify counted 116 PASS lines, and the recount here refused the same output."""
    repo = _repo(tmp_path, {
        "scripts/tool.py": "def double(x):\n    return 2 * x\n",
        "scripts/test_tool.py": "import sys\nsys.path.insert(0, 'scripts')\nimport tool\n"
                                f"assert tool.double(2) == 4\nprint({line!r})\n",
    }, ["scripts/tool.py"], "python3 scripts/test_tool.py")
    r = _reverify(repo, _pr(repo))
    assert r.returncode == rc, r.stdout + r.stderr
    assert ("contract 2 ok" in r.stdout) if rc == 0 else ("0 cases" in r.stderr), r.stdout + r.stderr


def test_a_closed_issue_with_no_spec_is_refused(tmp_path):
    repo = _tool_repo(tmp_path, REAL_TEST)
    r = _reverify(repo, _pr(repo, issue_id="ghost-9"))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "ghost-9" in r.stderr and "spec" in r.stderr


def test_a_set_constant_in_another_iteration_order_is_the_same_code():
    # PR #1141 round 2, major: _shape compared constants by repr(), and a frozenset's repr
    # follows its iteration order, which differs between a marshal-loaded .pyc and a fresh
    # compile. An honest import was called a stand-in on 7 of 30 warm-pyc runs. 1 and 9 share
    # a slot in an 8-slot table, so the two frozensets below iterate in different orders.
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "kipi_observer_under_test", DSSE / "real_path_observer" / "sitecustomize.py")
    obs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obs)
    a, b = frozenset([1, 9]), frozenset([9, 1])
    assert a == b and repr(a) != repr(b), "the fixture no longer shows two iteration orders"
    code = compile("def f(x):\n    return x in {1, 9}\n", "/r/tool.py", "exec")
    fn = next(c for c in code.co_consts if hasattr(c, "co_code"))
    swap = lambda f, s: f.replace(co_consts=tuple(s if isinstance(k, frozenset) else k for k in f.co_consts))
    one = code.replace(co_consts=tuple(swap(fn, a) if k is fn else k for k in code.co_consts))
    two = code.replace(co_consts=tuple(swap(fn, b) if k is fn else k for k in code.co_consts))
    assert obs._shape(one) == obs._shape(two)

#!/usr/bin/env python3
"""RED FIRST. This test pins the nightly gates workflow that moves the Mac's
02:15 Gates run into GitHub Actions (automation cleanup, Phase 7).

What a fresh clone can run: the capability gate's full suite,
validate-separation phase 1, and the prd-os tests.
What needs the Mac stays there: the launchd health check, `kipi check`'s
remote-coverage scan plus separation phases 2-4, which read instance dirs.

The spillover census (`prd_runner.py gates run`) is NOT here. Its ledgers are
untracked, so a fresh clone runs it over an empty population and prints an
all-clear (PR #478 review, reproduced with a depth-1 clone: "0 open total",
exit 0). This test requires that no step reads it, and requires the suites
green on main to be the ones whose failure fails the job.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "gates.yml"

# Words that mean a model is being called or a model credential is in reach.
MODEL_SURFACE = re.compile(r"\b(claude|anthropic|codex|openai|gemini)\b", re.I)


def _text() -> str:
    assert WORKFLOW.is_file(), f"missing {WORKFLOW.relative_to(ROOT)}"
    return WORKFLOW.read_text()


def _steps(text: str) -> list[str]:
    """Split the workflow into step blocks: each starts at a `- name:` line."""
    blocks = re.split(r"(?m)^\s*- name:", text)
    return blocks[1:]


def _step(text: str, needle: str) -> str:
    hits = [b for b in _steps(text) if needle in b]
    assert len(hits) == 1, f"expected exactly one step running {needle!r}, found {len(hits)}"
    return hits[0]


def _code_lines(text: str) -> str:
    """The workflow minus comment lines: a why-comment may name what the job
    refuses to do without the job doing it."""
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


def test_runs_nightly_and_by_hand_only():
    text = _text()
    on = text.split("\njobs:", 1)[0]
    assert re.search(r"(?m)^\s*schedule:\s*$", on), "no schedule trigger"
    assert re.search(r"cron:\s*['\"][0-9]+ [0-9]+ \* \* \*['\"]", on), "cron is not a daily fixed time"
    assert "workflow_dispatch" in on, "cannot be run by hand"
    assert "pull_request" not in on and "push:" not in on, "must not run on PRs or pushes"


def test_makes_no_model_call_and_reads_no_secret():
    code = _code_lines(_text())
    hit = MODEL_SURFACE.search(code)
    assert hit is None, f"model surface in a non-comment line: {hit.group(0)!r}"
    assert "secrets." not in code, "the nightly gates read no secret"


def test_failing_suites_are_the_full_push_suites():
    text = _text()
    cap = _step(text, "capability-gate.py")
    assert "--diff-base" not in cap, "the nightly capability gate must run the FULL suite"
    assert "continue-on-error" not in cap
    sep = _step(text, "validate-separation.py")
    assert re.search(r"validate-separation\.py 1\b", sep)
    assert "continue-on-error" not in sep
    prd = _step(text, "plugins/prd-os/tests/")
    assert "continue-on-error" not in prd


def test_the_whole_q_system_test_tree_runs():
    """ASK-6811: two tests sat red on main for days under a green nightly,
    because the full suite runs only DECLARED tests and this directory is
    scope-exempt. The whole directory runs, unfiltered."""
    trees = yaml.safe_load(_text())["jobs"]["trees"]
    parts = trees["strategy"]["matrix"]["part"]
    assert parts == list(range(1, len(parts) + 1)), "a number left out is a part of the tests left out"
    runs = [s["run"] for s in trees["steps"] if "gate_parts.py" in s.get("run", "")]
    assert runs == [f"python3 q-system/.q-system/scripts/gate_parts.py tree {d} --part ${{{{ matrix.part }}}} --of {len(parts)}"
                    for d in ("q-system/.q-system/tests/", "plugins/prd-os/tests/")]


def test_the_declared_tests_run_in_the_parts_of_one_plan():
    """ASK-3829: 58 of 90 minutes were one step on one machine. The plan picks once, a part runs
    what the plan gave it, and the join in `gates` is red for a part that left nothing."""
    jobs = yaml.safe_load(_text())["jobs"]
    runs = {j: "\n".join(s.get("run", "") for s in jobs[j]["steps"]) for j in GRADED}
    assert "capability-gate.py --repo-root . --plan-out" in runs["plan"]
    assert "gate_parts.py run --plan" in runs["tests"] and "gate_parts.py join --plan" in runs["gates"]
    assert jobs["tests"]["strategy"]["matrix"]["part"] == "${{ fromJSON(needs.plan.outputs.parts) }}"
    # A structure finding makes `plan` red; its tests still run (ASK-7886).
    assert jobs["tests"]["if"] == "${{ !cancelled() && needs.plan.outputs.parts }}"
    assert jobs["gates"]["if"] == "always()" and jobs["gates"]["needs"] == ["plan", "tests"]
    assert "if" not in jobs["plan"] and "if" not in jobs["trees"] and "needs" not in jobs["trees"]
    for j in ("tests", "trees"):
        assert jobs[j]["strategy"]["fail-fast"] is False, "one red part must not stop the others"
        assert jobs[j]["name"].startswith(f"{j} ${{{{ matrix.part"), "the filer reads the job's name"
    uploads = [s for j in ("plan", "tests") for s in jobs[j]["steps"] if "upload-artifact" in s.get("uses", "")]
    assert [u.get("if") for u in uploads] == ["${{ !cancelled() }}"] * 2, "a red plan or part still hands over"


GRADED = ("plan", "tests", "trees", "gates")


# The one step-level `if:` a check may carry, spelled exactly (ASK-7886).
RUN_ANYWAY = "${{ !cancelled() && steps.setup.outcome == 'success' }}"


def test_a_red_check_never_hides_the_next_one():
    """ASK-7886: a failed step skipped every step after it, so prd-os tests did not
    run in the 7 scheduled nights to 2026-12-23. Every check step runs unless setup
    failed, and `setup` is the last step before the first check."""
    f, seen = _filer(), set()
    jobs = yaml.safe_load(_text())["jobs"]
    known = {f.CAPABILITY_STEP, *f.STEP_PROBES}
    for job in ("trees", "gates"):
        steps = jobs[job]["steps"]
        first = next(i for i, s in enumerate(steps) if s.get("name") in known)
        assert steps[first - 1].get("id") == "setup", "setup must end right before the checks"
        assert not [s for s in steps[:first] if "if" in s], job
        assert all(s["name"] in known and s["if"] == RUN_ANYWAY for s in steps[first:]), job
        seen |= {s["name"] for s in steps[first:]}
    assert seen == known, "a check the filer does not know, or one that no job runs"
    assert f.CAPABILITY_STEP in [s.get("name") for s in jobs["plan"]["steps"]]


def test_full_suite_reads_the_times_file_and_only_times_has_the_token():
    gates = _jobs(_code_lines(_text()))["plan"]
    times, gate = _step(gates, "Times of the last runs on main"), _step(gates, "capability-gate.py")
    assert '--records 30 --out "$RUNNER_TEMP/seconds.json"' in times
    assert "KIPI_TEST_SECONDS: ${{ runner.temp }}/seconds.json" in gate
    assert "GH_TOKEN: ${{ github.token }}" in times and gates.count("github.token") == 1


def test_no_step_reads_an_untracked_ledger():
    code = _code_lines(_text())
    assert "gates run" not in code, "the census ledgers are untracked: it would report an empty population"
    assert "spillover" not in code


def test_design_chain_tests_cannot_skip_to_green():
    # dc-25: without a browser every design-chain test skips and the gate reads green.
    text = _text()
    assert "playwright install" in text, "no browser for the design-chain producers"
    cap = _step(text, "gate_parts.py run")
    assert re.search(r'DC_REQUIRE_REAL_PRODUCERS:\s*"1"', cap), "a skip would read as green"


def _jobs(text: str) -> dict[str, str]:
    """Each job's block, keyed by its id: the 2-space keys under `jobs:`."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([A-Za-z0-9_-]+):\s*$", body)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def _job_keys(block: str) -> dict[str, str]:
    """A job's own keys (4-space indent), never its steps' keys."""
    return {m.group(1): m.group(2).strip()
            for m in re.finditer(r"(?m)^    ([A-Za-z_-]+):(.*)$", block)}


# ASK-2262 (#478 reviewer): per-step checks miss the job-level ways to silence the
# nightly. Each of these keeps every step "running" in the text while the job can
# no longer fail, or never starts.
@pytest.mark.parametrize("job", ("plan", "tests", "trees", "gates"))
def test_the_gates_jobs_cannot_be_silenced_at_job_level(job):
    gates = _jobs(_code_lines(_text()))[job]
    # Job-level `if:` is held by test_the_declared_tests_run_in_the_parts_of_one_plan.
    assert "continue-on-error" not in gates, "no step in the gates job may swallow a failure"
    # Step-level `if:` is held to one exact spelling by
    # test_a_red_check_never_hides_the_next_one.
    # #484 review: the cheapest silencers live INSIDE a run: line, not in a key.
    for pat, why in RUN_LINE_SILENCERS:
        assert not re.search(pat, gates), why


# OPERATORS, not spellings (#484 round 3). A list of silencer spellings is an
# allowlist of what we thought of: `; true`, `|| echo skipped` and `set +o errexit`
# each passed the first one. GitHub runs `run:` under `bash -e`, so a gate line can
# only be silenced by an operator that suspends -e or replaces the exit code. The
# gates job needs none of them, so it may carry none. This bounds the class to
# operators; a new operator still needs a row here, which is the honest limit.
RUN_LINE_SILENCERS = (
    (r"\|\|", "`||` replaces a failing gate's exit code"),
    (r";", "`;` chains a command whose exit replaces the gate's"),
    (r"\bset\s+\+|\bset\s+-o\b|\+o\s+errexit", "`set +e` / `set +o errexit` suspends bash -e"),
    (r"(?m)^\s+shell:", "a `shell:` override can drop -e"),
    (r"(?m)(run:\s*|^\s+)!\s", "a leading `!` inverts, and -e ignores negated commands"),
)


@pytest.mark.parametrize("line,silenced", [
    ("        run: pytest plugins/prd-os/tests/ -q || true", True),
    # #484 round 2: `\b` after `:` cannot match at end of line, so this passed.
    ("        run: pytest plugins/prd-os/tests/ -q || :", True),
    ("        run: pytest plugins/prd-os/tests/ -q || : ; echo done", True),
    ("        run: pytest plugins/prd-os/tests/ -q; exit 0", True),
    ("        run: set +e; pytest plugins/prd-os/tests/ -q", True),
    # #484 round 3: the three spellings the old table let through.
    ("        run: pytest plugins/prd-os/tests/ -q; true", True),
    ("        run: pytest plugins/prd-os/tests/ -q || echo skipped", True),
    ("        run: set +o errexit\n          pytest plugins/prd-os/tests/ -q", True),
    ("        shell: bash {0}", True),
    ("        run: ! pytest plugins/prd-os/tests/ -q", True),
    ("        run: pytest plugins/prd-os/tests/ -q", False),
    ("        run: python3 validate-separation.py 1 --verbose", False),
    ("        run: pip install playwright pillow && python -m playwright install --with-deps chromium", False),
])
def test_silencer_patterns_fire_on_every_spelling(line, silenced):
    """A pattern table with no fixture of its own is a check nobody has seen fail."""
    hit = any(re.search(pat, line, re.M) for pat, _ in RUN_LINE_SILENCERS)
    assert hit is silenced, line


# #484 round 3: workflow_dispatch runs on any ref. A red BRANCH would file a
# false "nightly is red", and a green branch would close a real one. The issue
# speaks for main only, so both reporters say so.
MAIN_ONLY = "{} && github.ref == 'refs/heads/main'"


def test_a_red_run_files_through_the_filer():
    """The route out of a red run: no secret, one issue per (check, breaking
    commit), a named consumer (ASK-2262, ASK-3828). The dedup and the bisect are
    proven end to end in test_gates_red_filer.py; this pins the wiring."""
    text = _text()
    jobs = _jobs(_code_lines(text))
    reporters = sorted(j for j in jobs if j not in GRADED)
    assert reporters == ["report-green", "report-red"], f"unexpected reporter jobs {reporters}"
    rep = jobs["report-red"]
    keys = _job_keys(rep)
    assert keys.get("needs") == "[plan, tests, trees, gates]", "the reporter must follow every job"
    # 2026-12-29: a night over its limit ends "cancelled", failure() is false for it and
    # nobody was told (ASK-3829). always() also runs after a cancelled run.
    assert keys.get("if") == "${{ always() && github.ref == 'refs/heads/main' && " \
        "(contains(needs.*.result, 'failure') || contains(needs.*.result, 'cancelled') || contains(needs.*.result, 'skipped')) }}"
    assert re.search(r"(?m)^\s+issues:\s*write\s*$", rep), "needs issues: write"
    assert re.search(r"(?m)^\s+actions:\s*read\s*$", rep), "the filer reads the gates job's log"
    assert "github.token" in rep, "the built-in token, never a stored secret"
    assert "gh label create gates-red" in rep
    assert re.search(r"gates-red-filer\.py .*--run-id", rep.replace("\\\n", " ")), "the filer files"
    assert "fetch-depth: 0" in rep, "a shallow clone has no commits to bisect"
    # The consumer this route depends on. Without it the issue is an output nobody reads.
    fh = (ROOT / "q-system/.q-system/scripts/fleet-health-daily.py").read_text()
    assert '"id": "gates-red"' in fh and "--label" in fh


def _filer():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "gates_red_filer", ROOT / "q-system/.q-system/scripts/gates-red-filer.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_filer_knows_every_check_step_by_its_real_name():
    """The filer reads findings out of the step named CAPABILITY_STEP and re-runs
    any other step from STEP_PROBES. A renamed step or a restated command that
    drifted would make it file "step failed" with no bisect, so each name and
    each argv is pinned to the step that really runs it."""
    f = _filer()
    jobs = yaml.safe_load(_text())["jobs"]
    named = {s["name"]: s for j in ("trees", "gates") for s in jobs[j]["steps"] if "name" in s}
    for name, (argv, env) in f.STEP_PROBES.items():
        command = argv[1] if argv[0] == "pytest" else " ".join(argv)   # a tree part runs that directory
        assert command in named[name]["run"], f"{name!r} no longer runs {command!r}"
        assert env.items() <= {k: str(v).lower() if v is True else v for k, v in named[name].get("env", {}).items()}.items()


def test_a_green_run_closes_the_issue():
    """#484 review: without a closer the open issue outlives the fix, and the
    detector refiles (reopens) a Linear issue every morning over a green nightly."""
    grn = _jobs(_code_lines(_text()))["report-green"]
    keys = _job_keys(grn)
    assert keys.get("needs") == "[plan, tests, trees, gates]"
    assert keys.get("if") == MAIN_ONLY.format("success()"), \
        "the closer runs only on a green gates job, and only for main"
    assert re.search(r"(?m)^\s+issues:\s*write\s*$", grn) and re.search(r"(?m)^\s+actions:\s*read\s*$", grn)
    # The filer closes, so a green night near its limit says so instead of only closing (ASK-3829).
    assert "github.token" in grn and "gates-red-filer.py" in grn


def test_both_reporters_know_the_real_limit():
    """The filer warns at 75 percent of the limit it is told, so that number is the job's own."""
    jobs = _jobs(_code_lines(_text()))
    limit, = {_job_keys(jobs[j])["timeout-minutes"] for j in GRADED}
    for name in ("report-red", "report-green"):
        assert re.findall(r"--limit-minutes (\d+)", jobs[name]) == [limit], name


def test_two_runs_cannot_race_to_two_issues():
    """#484 review: read-then-create is a window; serialize the workflow."""
    top = _text().split("\njobs:", 1)[0]
    assert re.search(r"(?m)^concurrency:", top), "no workflow concurrency group"
    assert re.search(r"(?m)^  cancel-in-progress:\s*false\s*$", top), \
        "queue a second run, never cancel a running gate"


def test_names_no_machine_path():
    text = _text()
    for bad in ("/Users/", "/home/", "~/projects", "$HOME/projects"):
        assert bad not in text, f"machine path {bad!r} in a public workflow"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", *sys.argv[1:]]))


def installed(job_text):
    """Every package a job's `pip install` lines name."""
    out = set()
    for line in re.findall(r"pip install ([^&\n]+)", job_text):
        out |= {w.strip("\"'") for w in line.split() if w != "-e"}
    return out


def test_the_red_night_prober_installs_what_the_checks_do():
    """gates-red-filer.py re-runs a failed check per commit in report-red. A package only the
    gates job has makes every probe red, so the wrong commit gets the blame (ASK-7886)."""
    text = WORKFLOW.read_text()
    checks, rest = text.split("\n  report-red:", 1)
    prober = rest.split("\n  report-green:", 1)[0]
    assert {"pytest", "lefthook==2.1.6", "uv", "plugins/kipi-core/kipi-mcp[dev]"} <= installed(checks)
    assert installed(checks) == installed(prober)
    # An installed kipi-mcp hides the probed commit's own source (review of PR 1592).
    assert "pip uninstall -y kipi-mcp" in prober

"""Parallel when we can, sequential when we have to (RULE-2026-12-15-PARALLEL, ASK-7123).

Drives the shipped CLI (parallel_eligibility.py decide) and the shipped dispatcher
gate block (cut from kipi-dispatch.sh by its markers), never a copy. The disk
floor is the real worktree-disk-floor.py, pointed at a temp config whose floor is
0 GB (always met) or 10^9 GB (never met), so the floor case is a real refusal.

Each verdict case has its twin: the same fixture with one fact flipped (a shared
file, a link, the floor) must flip the verdict. A test where both twins pass on
the same answer proves nothing.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system/.q-system/scripts"
CLI = SCRIPTS / "parallel_eligibility.py"
DISPATCH = ROOT / "kipi-dispatch.sh"
sys.path.insert(0, str(SCRIPTS))
import parallel_eligibility as pe  # noqa: E402


def dor(*files: str) -> str:
    return ("## Definition of Ready\n\n* **Outcome:** x\n"
            f"* **Files:** {', '.join('`%s`' % f for f in files)}\n"
            "* **Check:** pytest -q\n")


def blocks(target: str) -> dict:
    return {"nodes": [{"type": "blocks", "relatedIssue": {"identifier": target}}]}


@pytest.fixture
def env(tmp_path):
    def make(floor_gb: float) -> dict:
        cfg = tmp_path / f"reaper-{floor_gb}.json"
        cfg.write_text(json.dumps({"refuse_worktree_below_gb": floor_gb}))
        e = dict(os.environ)
        e["KIPI_WORKTREE_REAPER_CONFIG"] = str(cfg)
        return e
    return make


def run(tmp_path, env, issues: dict, cand: str, live: str, floor_gb: float = 0):
    path = tmp_path / "issues.json"
    path.write_text(json.dumps(issues))
    r = subprocess.run([sys.executable, str(CLI), "decide", "--candidate", cand,
                        "--live", live, "--issues-json", str(path)],
                       capture_output=True, text=True, env=env(floor_gb), timeout=120)
    return r.returncode, r.stdout.strip()


# --- the four cases the ticket names ----------------------------------------

def test_disjoint_files_no_depends_on_is_parallel(tmp_path, env):
    issues = {"ASK-1": {"description": dor("a/one.py")},
              "ASK-2": {"description": dor("b/two.py")}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 0, out
    assert out.startswith("parallel") and pe.RULE_ID in out


def test_shared_file_is_sequential(tmp_path, env):
    issues = {"ASK-1": {"description": dor("a/one.py", "kipi-dispatch.sh")},
              "ASK-2": {"description": dor("b/two.py", "kipi-dispatch.sh")}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 1, out
    assert "share files" in out and "kipi-dispatch.sh" in out


@pytest.mark.parametrize("payload", [
    {"ASK-1": {"description": dor("a/one.py")},
     "ASK-2": {"description": dor("b/two.py"), "relations": blocks("ASK-1")}},
    {"ASK-1": {"description": dor("a/one.py"),
               "inverseRelations": {"nodes": [{"type": "blocks", "issue": {"identifier": "ASK-2"}}]}},
     "ASK-2": {"description": dor("b/two.py")}},
], ids=["linear-blocks", "linear-blocked-by"])
def test_depends_on_link_is_sequential(tmp_path, env, payload):
    rc, out = run(tmp_path, env, payload, "ASK-1", "ASK-2")
    assert rc == 1, out
    assert "linked" in out


def test_under_disk_floor_starts_no_extra_lane(tmp_path, env):
    issues = {"ASK-1": {"description": dor("a/one.py")},
              "ASK-2": {"description": dor("b/two.py")}}
    # control: the same disjoint pair passes with the floor met
    assert run(tmp_path, env, issues, "ASK-1", "ASK-2", floor_gb=0)[0] == 0
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2", floor_gb=1e9)
    assert rc == 1, out
    assert "free disk under the floor" in out


# --- fail-closed edges --------------------------------------------------------

# UNKNOWN SCOPE RUNS BESIDE DECLARED WORK, ONE AT A TIME (ASK-7760). Measured
# 2026-12-21: 49 of 111 startable tickets named no file (chief's lesson tickets
# say "decided by the builder from recon"), 36 passes in 24 h were refused
# "declares no files", and about 22 tickets could run at once. A ticket that
# names no file now conflicts only with another such ticket in the repo.
def test_undeclared_files_runs_beside_declared_work(tmp_path, env):
    issues = {"ASK-1": {"description": "no dor here"},
              "ASK-2": {"description": dor("b/two.py")}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 0 and "names no file" in out, out
    # symmetric: the declared candidate beside an unknown-scope live run
    rc, out = run(tmp_path, env, issues, "ASK-2", "ASK-1")
    assert rc == 0 and "names no file" in out, out


def test_two_unknown_scope_tickets_stay_sequential(tmp_path, env):
    # the twin: flip the live ticket to unknown scope and the verdict flips
    issues = {"ASK-1": {"description": "no dor here"},
              "ASK-2": {"description": "also no dor, no file named"}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 1 and "both name no file" in out, out


LESSON_DOR = ("Caption APIs block headless calls\n\n## Definition of Ready\n\n"
              "* Outcome: the builder names the change from recon\n"
              "* Files: decided by the builder from recon; the change lives in the repo "
              "of this ticket's project\n* Check: the builder proposes the check\n")


def test_a_lesson_ticket_runs_beside_a_declared_run(tmp_path, env):
    # the live shape of ASK-7584, refused at 04:08Z on 2026-12-21
    issues = {"ASK-1": {"description": LESSON_DOR},
              "ASK-2": {"description": dor("b/two.py")},
              "ASK-3": {"description": LESSON_DOR}}
    assert run(tmp_path, env, issues, "ASK-1", "ASK-2")[0] == 0
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2,ASK-3")
    assert rc == 1 and "ASK-3" in out and "both name no file" in out, out


def test_unreadable_live_issue_is_sequential(tmp_path, env):
    issues = {"ASK-1": {"description": dor("a/one.py")}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 1 and "live ASK-2 declares no files" in out, out


def test_same_issue_as_live_is_sequential(tmp_path, env):
    issues = {"ASK-1": {"description": dor("a/one.py")}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-1")
    assert rc == 1 and "itself the live run" in out, out


def test_every_live_issue_is_checked(tmp_path, env):
    issues = {"ASK-1": {"description": dor("a/one.py")},
              "ASK-2": {"description": dor("b/two.py")},
              "ASK-3": {"description": dor("a/one.py")}}
    assert run(tmp_path, env, issues, "ASK-1", "ASK-2")[0] == 0
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2,ASK-3")
    assert rc == 1 and "ASK-3" in out, out


def test_untickled_path_beside_a_backticked_one_still_counts():
    # prd_split keeps only backticked spans; this must keep both, or b.py
    # would be dropped and read as disjoint.
    files, _ = pe.dor_files("## Definition of Ready\n\n* **Files:** `a/a.py`, b/b.py\n")
    assert files is not None and "b/b.py" in files


@pytest.mark.parametrize("files", [
    ("/Users/x/projects/kipi-system/kipi-dispatch.sh", "q-system/.q-system/scripts/a.py"),
    ("~/Library/LaunchAgents/com.kipi.dispatch.plist", "q-system/.q-system/scripts/a.py"),
    ("\\~/projects/chief/x.md", "q-system/.q-system/scripts/a.py"),
    ("https://example.com/x.py", "q-system/.q-system/scripts/a.py"),
], ids=["absolute", "tilde", "linear-escaped-tilde", "url"])
def test_a_span_outside_the_repo_makes_the_pair_sequential(tmp_path, env, files):
    # PR #1216 review r1, major: the parser used to DROP these spans and let the
    # surviving repo paths decide, so a shared file written absolute in one DoR
    # read as disjoint. The control below is the same pair with the span removed.
    issues = {"ASK-1": {"description": dor(*files)},
              "ASK-2": {"description": dor("kipi-dispatch.sh", "b/two.py")}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 1 and "declares no files" in out, out
    issues["ASK-1"] = {"description": dor(files[1])}
    assert run(tmp_path, env, issues, "ASK-1", "ASK-2")[0] == 0


def test_a_declared_glob_reaches_the_overlap_check(tmp_path, env):
    issues = {"ASK-1": {"description": dor("q-system/.q-system/scripts/*.py")},
              "ASK-2": {"description": dor("q-system/.q-system/scripts/b.py")}}
    files, _ = pe.dor_files(dor("q-system/.q-system/scripts/*.py"))
    assert files == ["q-system/.q-system/scripts/*.py"]
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 1 and "share files" in out, out


def test_an_unreadable_glob_is_undeclared_not_dropped():
    files, why = pe.dor_files(dor("q-system/*.py#L10", "b/two.py"))
    assert files is None and "cannot read" in why, (files, why)


def test_unticked_prose_line_keeps_its_paths():
    d = ("## Definition of Ready\n\n* **Files:** kipi-dispatch.sh and q/a.py (new), "
         "plus the test.\n")
    files, why = pe.dor_files(d)
    assert files is not None and "kipi-dispatch.sh" in files and "q/a.py" in files, why


@pytest.mark.parametrize("a,b,overlap", [
    ("x/y.py", "x/y.py", True),
    ("x/", "x/y.py", True),
    ("x", "x/y/z.py", True),
    ("x/*.py", "x/y.py", True),
    ("x/**", "x/deep/y.py", True),
    ("x/*.py", "x/*.sh", True),
    ("converge.sh", "q/converge.sh", True),
    ("x/y.py", "x/z.py", False),
    ("x/y.py", "xx/y.py", False),
    ("x/*.py", "z/y.py", False),
])
def test_paths_overlap(a, b, overlap):
    assert pe.paths_overlap(a, b) is overlap
    assert pe.paths_overlap(b, a) is overlap


# --- wiring: the dispatcher really asks, before it spends anything ------------

def _dispatch_text() -> str:
    return DISPATCH.read_text(encoding="utf-8")


def test_gate_sits_before_anything_is_spent():
    text = _dispatch_text()
    gate = text.index("parallel_lane_gate || exit 0")
    assert gate < text.index("if ! branch_guard; then")
    assert gate < text.index('printf \'%s\' "$((DISPATCHED_TODAY + 1))" > "$COUNT_FILE"')
    assert gate > text.index("REVIEW_NEXT=\"$(printf")  # after the last NEXT rewrite


def _gate_script(tmp_path, issues: dict, live: str, floor_gb: float, env) -> subprocess.CompletedProcess:
    text = _dispatch_text()
    block = text[text.index("# --- PARALLEL-LANE GATE:BEGIN"):text.index("# --- PARALLEL-LANE GATE:END ---")]
    ij = tmp_path / "gate-issues.json"
    ij.write_text(json.dumps(issues))
    script = tmp_path / "gate.sh"
    script.write_text(
        "set -uo pipefail\n"
        'say() { echo "SAY: $*"; }\n'
        f'live_issues_in() {{ printf %s "{live}"; }}\n'
        f'REPO="{ROOT}"; LOG="{tmp_path}/log"; NEXT=ASK-1; TARGET_NAME=alpha; TARGET_PATH=/repos/alpha\n'
        f'SHARED_LANE=1; PASS_ENTERED=alpha; PARALLEL_ISSUES_JSON="{ij}"\n'
        + block +
        "\nparallel_lane_gate && echo GATE=start || echo GATE=hold\necho \"ENTERED=[$PASS_ENTERED]\"\n")
    return subprocess.run(["bash", str(script)], capture_output=True, text=True,
                          env=env(floor_gb), timeout=120)


def test_dispatcher_gate_starts_disjoint_and_holds_shared(tmp_path, env):
    disjoint = {"ASK-1": {"description": dor("a/one.py")},
                "ASK-2": {"description": dor("b/two.py")}}
    shared = {"ASK-1": {"description": dor("a/one.py")},
              "ASK-2": {"description": dor("a/one.py")}}
    r = _gate_script(tmp_path, disjoint, "ASK-2", 0, env)
    assert "GATE=start" in r.stdout, r.stdout + r.stderr
    assert "ENTERED=[alpha]" in r.stdout, r.stdout
    r = _gate_script(tmp_path, shared, "ASK-2", 0, env)
    assert "GATE=hold" in r.stdout and "nothing claimed" in r.stdout, r.stdout
    # a refusal entered nothing, so the pinned fill loop must read entered='' and stop
    assert "ENTERED=[]" in r.stdout, r.stdout
    r = _gate_script(tmp_path, disjoint, "ASK-2", 1e9, env)
    assert "GATE=hold" in r.stdout and "floor" in r.stdout, r.stdout


def test_dispatcher_gate_is_inert_for_a_free_repo(tmp_path, env):
    text = _dispatch_text()
    block = text[text.index("# --- PARALLEL-LANE GATE:BEGIN"):text.index("# --- PARALLEL-LANE GATE:END ---")]
    script = tmp_path / "free.sh"
    script.write_text("set -uo pipefail\nsay() { :; }\nSHARED_LANE=0; REPO=/nonexistent\n"
                      + block + "\nparallel_lane_gate && echo GATE=start\n")
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=30)
    assert "GATE=start" in r.stdout, r.stdout + r.stderr


# --- ASK-7473: files a DoR does not declare -----------------------------------
# Measured 2026-12-20: files were readable for 1 of 27 ready kipi-system tickets,
# so the capacity lanes (ASK-7444, ASK-7470) never got a parallel verdict there.

def test_linear_autolinked_filename_in_a_files_line_is_read():
    # Linear rewrites a bare `x.sh` into [x.sh](<http://x.sh>); the parser read that
    # as a URL outside the repo (ASK-7472, ASK-7424 on 2026-12-20).
    files, note = pe.dor_files("## Definition of Ready\n\n* **Files:** "
                               "[kipi-dispatch-pinned.sh](<http://kipi-dispatch-pinned.sh>), "
                               "q-system/.q-system/scripts/test/t.sh\n")
    assert files is not None, note
    assert "kipi-dispatch-pinned.sh" in files


def test_no_files_line_uses_the_files_the_body_names(tmp_path, env):
    issues = {"ASK-1": {"description": "launchd job failing. Fix `launchd-health-check.py`."},
              "ASK-2": {"description": "alerts dedupe in alert-to-linear.py and its test."}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 0, out
    assert "derived from the ticket text" in out, out
    # twin: the live ticket names the same script by its full path
    issues["ASK-2"] = {"description": "see q-system/.q-system/scripts/launchd-health-check.py"}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 1 and "share files" in out, out


def test_a_file_the_ticket_only_cites_is_not_one_it_changes(tmp_path, env):
    # The lines our filing scripts write, as they stand in ASK-7307, ASK-7415 and ASK-7759: three
    # picks refused on 2026-12-23 11:49 to 11:52 PT over files no ticket would edit (ASK-7444).
    cited = ("Consumer: q-system/.q-system/scripts/linear-alert-triage.py\n"
             "Action: promotes it to [linear-worker.sh](<http://linear-worker.sh>), which fixes it\n"
             "Done when: [alert-to-linear.py](<http://alert-to-linear.py>) counts no repeat.\n"
             "* **Not doing:** Changing `q-system/.q-system/scripts/linear-route-decide.py` routing.\n"
             "From q-system/output/rca/rca-chief-and-queue-circling-2026-12-21.md, plan Part 0.\n"
             "Promoted from a fleet alert by [linear-alert-triage.py](<http://linear-alert-triage.py>).\n")
    issues = {"ASK-1": {"description": cited + "Fix `one.py`."}, "ASK-2": {"description": cited + "Fix `two.py`."}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 0, out
    # twin: the same file named as the thing to change
    issues["ASK-2"] = {"description": cited + "Fix `one.py`."}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 1 and "one.py" in out, out


def test_body_files_meet_declared_files_by_basename(tmp_path, env):
    issues = {"ASK-1": {"description": "the tick dies in kipi-dispatch.sh"},
              "ASK-2": {"description": dor("kipi-dispatch.sh", "q-system/.q-system/scripts/a.py")}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 1 and "share files" in out, out
    issues["ASK-2"] = {"description": dor("q-system/.q-system/scripts/a.py")}
    assert run(tmp_path, env, issues, "ASK-1", "ASK-2")[0] == 0


def test_unknown_files_line_falls_back_to_the_body(tmp_path, env):
    body = ("## Definition of Ready\n\n* **Files:** unknown\n\nThe job in "
            "`launchd-health-check.py` exits 2.\n")
    files, note = pe.item_from_payload("ASK-1", {"description": body}).files, ""
    assert files == ["launchd-health-check.py"]


@pytest.mark.parametrize("name", [
    "styles.csv", "worker.cjs", "fix.diff", "fix.patch", "events.ndjson",
])
def test_body_files_reads_an_extension_the_allow_list_missed(name):
    assert pe.body_files(f"the ticket changes `{name}`") == [name]
    assert pe.body_files(f"the ticket changes `some/dir/{name}`") == [name]


def test_a_body_csv_path_meets_a_declared_csv(tmp_path, env):
    # PR #1300 re-review, major: the extension allow-list had no csv, so a body
    # naming this full path derived only the .sh and the gate ruled parallel
    # against a live ticket that declared the same csv.
    csv = "plugins/kipi-design/skills/ui-ux-pro-max/data/styles.csv"
    body = ("Row 77 of `%s` shipped with unquoted commas. Re-align it to 22 "
            "columns and add a width gate in "
            "`q-system/.q-system/scripts/test/test-styles-csv-width.sh`." % csv)
    issues = {"ASK-A": {"description": body},
              "ASK-B": {"description": dor(csv)}}
    assert "styles.csv" in pe.item_from_payload("ASK-A", issues["ASK-A"]).files
    rc, out = run(tmp_path, env, issues, "ASK-A", "ASK-B")
    assert rc == 1 and "share files" in out, out


def test_a_body_that_names_no_file_is_unknown_scope(tmp_path, env):
    issues = {"ASK-1": {"description": "compare two reviewers on ten PRs"},
              "ASK-2": {"description": dor("b/two.py")}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 0 and "names no file" in out, out
    issues["ASK-2"] = {"description": "and a second ticket naming nothing"}
    assert run(tmp_path, env, issues, "ASK-1", "ASK-2")[0] == 1


def test_a_derived_set_meets_the_test_of_a_file_it_names(tmp_path, env):
    # PR #1300 review r1, major: "x.py and its test" derived only x.py, and a
    # ticket naming test_x.py read as disjoint.
    issues = {"ASK-1": {"description": "alerts dedupe in alert-to-linear.py and its test."},
              "ASK-2": {"description": "update test_alert_to_linear.py"}}
    rc, out = run(tmp_path, env, issues, "ASK-1", "ASK-2")
    assert rc == 1 and "same module" in out, out
    issues["ASK-2"] = {"description": "update test-alert-to-linear.sh"}
    assert run(tmp_path, env, issues, "ASK-1", "ASK-2")[0] == 1
    issues["ASK-2"] = {"description": "update test_stall_check.py"}
    assert run(tmp_path, env, issues, "ASK-1", "ASK-2")[0] == 0


def test_the_test_file_of_the_check_counts():
    # The order takes it, so two tickets that share it share a file (PR 1837, first read).
    files, _ = pe.dor_files("## Definition of Ready\n\n* **Files:** `a/one.py`\n"
                            "* **Check:** `python3 -m pytest -q a/test_both.py`\n")
    assert files == ["a/one.py", "a/test_both.py"]


def test_the_open_parts_own_test_is_among_its_files():
    text = ("## Definition of Ready\n- **Files:** `a/tool.py`\n- **Check:** `python3 -m pytest -q a/test_one.py`\n"
            "- [x] Part 1: one. Check: `python3 -m pytest -q a/test_one.py`\n"
            "- [ ] Part 2: two. Check: `python3 -m pytest -q a/test_two.py`\n")
    assert pe.dor_files(text)[0] == ["a/tool.py", "a/test_two.py"]

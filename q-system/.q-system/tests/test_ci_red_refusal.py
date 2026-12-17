#!/usr/bin/env python3
"""ASK-7321 (added 2026-12-17): a red-CI refusal is CI red, never "no verdict".

THE SCAR. chief #604: the reviewer's light lane refused a red head (validate's
docs-pr-close-guard wanted a `skip` line), exited 1 and wrote nothing. converge
paged "review produced no verdict" (ASK-7314) and review-redrive.py spent its one
re-review on it. The one CI line that said what to fix reached nobody.

RED FIRST: on main there is no ci_red.py, the light lane writes no record,
converge's no-verdict stop never asks, and review-redrive offers the head.

NEVER A LIVE PATH: records live in tmp_path; gh is never called (the log fetcher is
a lambda, list_prs a fixture).
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ci = _load("ci_red_under_test", SCRIPTS / "ci_red.py")
HEAD = "a" * 40
# The shape `gh run view --log-failed` prints, with the docs-pr-close-guard refusal.
LOG = ("validate\tdocs-pr-close-guard\t2026-12-17T21:02:11.1234567Z ##[group]Run python3 docs-pr-close-guard.py\n"
       "validate\tdocs-pr-close-guard\t2026-12-17T21:02:11.2234567Z checking PR body\n"
       "validate\tdocs-pr-close-guard\t2026-12-17T21:02:11.3234567Z ##[error]PR body names ASK-6867 but no "
       "`skip ASK-6867` line: a docs-only PR must not close its ticket\n"
       "validate\tdocs-pr-close-guard\t2026-12-17T21:02:11.4234567Z ##[error]Process completed with exit code 1.\n")


def test_the_first_error_line_is_the_guards_own_words():
    line = ci.first_error_line(LOG)
    assert line.startswith("PR body names ASK-6867 but no `skip ASK-6867` line")


def test_a_log_with_no_error_word_falls_back_to_its_last_line():
    assert ci.first_error_line("x\t y\t2026-12-17T00:00:00Z all quiet\n") == "all quiet"


def test_the_record_sits_beside_the_verdict_record(tmp_path):
    p = ci.path_for(str(tmp_path), "assafkip/chief", 604)
    assert pathlib.Path(p).name == "assafkip_chief__pr-604.ci-red.json"


def test_written_then_read_at_its_head_only(tmp_path):
    rec = ci.build(604, HEAD, ["validate"], lambda name: LOG)
    p = ci.path_for(str(tmp_path), "assafkip/chief", 604)
    pathlib.Path(p).write_text(json.dumps(rec))
    got = ci.read(p, HEAD)
    assert ci.summary(got).startswith("validate: PR body names ASK-6867")
    assert ci.read(p, "b" * 40) is None   # a push makes it stale


def test_review_redrive_does_not_offer_a_red_head(tmp_path):
    """The one re-review per head is not spent on a red build."""
    rr = _load("rr_ci_red_under_test", SCRIPTS / "review-redrive.py")
    pr = {"number": 604, "isDraft": False, "headRefName": "sana/ask-6867-bot-review-doc",
          "title": "ASK-6867 bot review doc", "headRefOid": HEAD,
          "url": "https://github.com/assafkip/kipi-system/pull/604", "statusCheckRollup": []}
    rr.CI.list_prs = lambda repo_dir: [pr]
    rr.slug_for_repo = lambda repo_dir: "assafkip/chief"
    # Control first: with no record the absent reviewer slot IS offered.
    assert [c["pr"] for c in rr.candidates("/nonexistent-repo", tmp_path)] == [604]
    pathlib.Path(ci.path_for(str(tmp_path), "assafkip/chief", 604)).write_text(
        json.dumps(ci.build(604, HEAD, ["validate"], lambda name: LOG)))
    assert rr.candidates("/nonexistent-repo", tmp_path) == []
    # A push moves the head: the stale record no longer holds the PR back.
    pr["headRefOid"] = "c" * 40
    assert [c["pr"] for c in rr.candidates("/nonexistent-repo", tmp_path)] == [604]


def test_the_light_lane_refusal_writes_the_record():
    src = (SCRIPTS / "pr-review-agent.sh").read_text()
    start = src.index('echo "REFUSING (light lane): CI is red')
    branch = src[src.rindex("fail:*)", 0, start):src.index("exit 1 ;;", start)]
    assert '"$SCRIPT_DIR/ci_red.py" write' in branch


def test_convergess_no_verdict_stop_asks_for_a_red_head_first():
    src = (SCRIPTS / "converge.sh").read_text()
    stop = src.index('if [ "$GATE" = "20" ]; then')
    page = src.index("review produced no verdict on round", stop)
    block = src[stop:page]
    assert '"$SCRIPT_DIR/ci_red.py" read' in block and "CI red" in block

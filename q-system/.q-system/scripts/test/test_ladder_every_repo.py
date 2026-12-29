#!/usr/bin/env python3
"""The fourth round reaches every reviewed repository (ASK-3829).

Scar of 2026-12-28: the ladder listed only repositories whose dispatch row is on, so a
change refused at the review cap in any other repository had no mover.
Run: python3 -m pytest -q q-system/.q-system/scripts/test/test_ladder_every_repo.py
"""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
GUARD = """if grep -q old-client; then echo '{"permissionDecision":"deny"}'; fi\n"""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def cl(tmp_path, monkeypatch):
    """cap-ladder.py on a home of its own: registry, records, state and guard are all here."""
    for name in ("TARGETS", "REVIEWS", "STATE", "RUNS", "FINISH_RUNS", "ATTEMPTS"):
        monkeypatch.delenv(f"CAP_LADDER_{name}", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    guard = tmp_path / ".claude/hooks/ps-archive-deny.sh"
    guard.parent.mkdir(parents=True)
    guard.write_text(GUARD)
    rows = []
    for name in ("plain", "old-client", "unread"):
        repo = tmp_path / name
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin",
                        f"https://github.com/o/{name}.git"], check=True)
        rows.append({"name": name, "path": str(repo)})
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"skeleton": {"name": "home", "remote": "https://github.com/o/home.git"},
                                    "instances": rows}))
    monkeypatch.setenv("CAP_LADDER_REGISTRY", str(registry))
    reviews = tmp_path / ".config/kipi/pr-reviews"
    reviews.mkdir(parents=True)
    for name in ("o_plain__pr-4.refused.json", "o_old-client__pr-1.verdict.json", "o_no_row__pr-2.verdict.json"):
        (reviews / name).write_text("{}")
    return load("cl_every_repo", "cap-ladder.py")


def capped(cl, slug, n):
    p = cl.REVIEWS / f"{slug.replace('/', '_')}__pr-{n}.verdict.json"
    p.write_text(json.dumps({"usable": True, "usable_round": 3, "verdict": "REQUEST CHANGES",
                             "head_sha": "h1"}))


def pr(n, branch="sana/ask-9", title="t"):
    return {"number": n, "headRefName": branch, "headRefOid": "h1", "title": title}


def test_a_refused_record_with_no_dispatch_row_is_a_target(cl, tmp_path):
    out = []
    got = {t["slug"]: t for t in cl.targets(out)}
    assert list(got) == ["o/home", "o/no_row", "o/plain"]      # "unread" has no record
    assert got["o/plain"] == {"slug": "o/plain", "project": "plain", "path": str(tmp_path / "plain"), "reviewed_only": True}
    assert "reviewed_only" not in got["o/home"]
    assert len(out) == 1 and "o/old-client" in out[0] and "RULE-2026-10-23-B" in out[0]


def test_a_guard_that_cannot_answer_leaves_the_repository_out(cl, tmp_path):
    (tmp_path / ".claude/hooks/ps-archive-deny.sh").write_text("exit 3\n")
    out = []
    assert [t["slug"] for t in cl.targets(out)] == ["o/home"]
    assert len(out) == 3
    cl.REGISTRY.unlink()                                       # no home row: nobody skips the guard
    assert cl.targets() == []


def test_what_no_rung_can_do_is_named(cl, tmp_path):
    for n in (5, 6, 7):
        capped(cl, "o/plain", n)
    listed = [("o/no_row", pr(2)), ("o/plain", pr(5, "kipi-sync/main", "carry ASK-1")),
              ("o/plain", pr(6, "feature", "a title")), ("o/plain", pr(7)),
              ("o/plain", pr(8, "kipi-sync/other"))]
    lines = cl.coverage_lines(cl.targets(), listed)
    assert "o/no_row, o/plain" in lines[0]
    assert any("o/no_row" in x and "local path" in x for x in lines)
    assert any("o/no_row" in x and "Linear project" in x for x in lines)
    sync = [x for x in lines if "o/plain#5" in x]
    assert len(sync) == 1 and "pr-owner.py" in sync[0] and ".kipi-no-dispatch" not in sync[0]
    assert [x for x in lines if "o/plain#6" in x and "no ticket" in x]
    assert not [x for x in lines if "#7" in x or "#8" in x]
    (tmp_path / "plain/.kipi-no-dispatch").write_text("")
    assert any("o/plain#5" in x and ".kipi-no-dispatch" in x for x in cl.coverage_lines(cl.targets(), listed))
    assert cl.issue_of_pr("kipi-sync/main", "carry ASK-1") == ""


@pytest.mark.parametrize("branch", ["sana/ask-1", "sana/ask-1-own-files", ""], ids=["bare", "suffix", "no-pr"])
def test_no_worker_means_one_cause_and_never_a_close(tmp_path, branch):
    """The real script over 9 days, on the fake GitHub, Linear and Fable of test_cap_ladder.py."""
    world = load("ladder_world", "test/test_cap_ladder.py")
    lane = load("ladder_lane", "test/test_cap_ladder_suffix_lane.py")
    env = lane.suffix_world(world, str(tmp_path), [(10, branch)] if branch else [])
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "kipi-system", "path": "", "reviewed_only": True}])
    (tmp_path / "reviews/o_r__pr-10.verdict.json").write_text(json.dumps(
        {"usable": True, "usable_round": 3, "verdict": "REQUEST CHANGES"}))
    out = []
    for day in range(10, 19):
        if day == 14 or not branch:        # led() moves an open PR's head: a new head gets its own cause
            world.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
        env["CAP_LADDER_NOW"] = f"2026-11-{day}T04:40:00+00:00"
        out.append(world.ladder(env, "--apply"))
    assert "rung 1 (rca) taken" in out[0] and "waits for a builder" in out[-1]
    taken = [x for x in "".join(out).splitlines() if "taken on its" in x]
    assert len(taken) == (2 if branch else 1) and all("rung 1 " in x for x in taken)
    assert not [x for x in world.log(env, "gh") if x[:2] == ["pr", "close"]]
    sync = world.log(env, "sync")
    assert not [x for x in sync if x[0] == "requeue"]
    assert [x for x in sync if x[0] == "progress" and "no worker enters o/r" in x[2]]
    # Held before the dispatch row went off: its event must not requeue the ticket either.
    (tmp_path / "reviews/o_r__pr-10.verdict.json").unlink()
    (tmp_path / "attempts.json").write_text("{}")
    state = Path(env["CAP_LADDER_STATE"])
    rows = json.loads(state.read_text())
    rows["ASK-1"].update(held=True, decision={}, snapshot={"desc_hash": "old"})
    state.write_text(json.dumps(rows))
    assert "no worker enters o/r" in world.ladder(env, "--apply")
    assert not [x for x in world.log(env, "sync") if x[0] == "requeue"]

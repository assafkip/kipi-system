#!/usr/bin/env python3
"""ASK-6627 Part 2: the duplicate check at filing. Jev is ALWAYS a stub here.

No test in this file reaches the vendor or a live Linear: `judge` is a lambda, the
HTTP layer is a monkeypatched urlopen, and Linear is the FakeLinear of
test_alert_to_linear.py. The measurement that sets the real threshold is a separate,
hand-run script (see THRESHOLD_EVIDENCE in dup_at_filing.py).
"""
import importlib.util
import io
import json
import os
import urllib.error

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


dup = _load("dup_at_filing_t", os.path.join(SCRIPTS, "dup_at_filing.py"))
atl = _load("alert_to_linear_t", os.path.join(SCRIPTS, "alert-to-linear.py"))
slc = _load("spillover_linear_check_t", os.path.join(SCRIPTS, "spillover-linear-check.py"))
base = _load("test_alert_to_linear_t", os.path.join(HERE, "test_alert_to_linear.py"))

MSG = "[kipi-system] read-first-gate.py:162 misses a subagent transcript, so the gate fires on a clean read"
EXISTING = {"id": "uuid-7", "identifier": "ASK-7",
            "title": "read-first-gate.py blocks a subagent that did read the file",
            "description": "q-system/.q-system/read-first-gate.py line 162 ignores the subagent transcript",
            "project": {"id": "proj-kipi"}}
UNRELATED = {"id": "uuid-8", "identifier": "ASK-8", "title": "daily digest posts twice",
             "description": "daily-linear-digest.py runs under two plists"}
NEW = {"identifier": "", "title": MSG, "description": MSG}


# --- stage 1: deterministic candidates ---------------------------------------

def test_a_shared_path_makes_a_candidate_and_an_unrelated_ticket_does_not():
    got = dup.candidate_pairs(NEW, [EXISTING, UNRELATED])
    assert [c["identifier"] for c, _ in got] == ["ASK-7"]
    assert "path" in got[0][1]


def test_a_ticket_is_never_its_own_candidate():
    me = {**EXISTING, "identifier": "ASK-7"}
    assert dup.candidate_pairs({**NEW, "identifier": "ASK-7"}, [me]) == []


def test_an_id_mention_a_shared_pr_and_title_overlap_each_make_a_candidate():
    a = {"identifier": "", "title": "gate X is wrong", "description": "see ASK-41"}
    assert dup.candidate_pairs(a, [{"identifier": "ASK-41", "title": "zzz", "description": ""}])
    b = {"identifier": "", "title": "x", "description": "PR #812 review"}
    assert dup.candidate_pairs(b, [{"identifier": "ASK-1", "title": "y", "description": "from #812"}])
    t = {"identifier": "", "title": "lessons drift skeleton lacks entries", "description": ""}
    assert dup.candidate_pairs(t, [{"identifier": "ASK-2", "title": "lessons drift skeleton lacks entries again", "description": ""}])


def test_the_pair_cap_bounds_how_many_pairs_jev_can_be_asked_about():
    pool = [{"identifier": f"ASK-{i}", "title": "t", "description": "touches read-first-gate.py"} for i in range(30)]
    assert len(dup.candidate_pairs(NEW, pool)) == dup.MAX_PAIRS


# --- stage 2: the decision, fail open ----------------------------------------

def test_at_or_above_the_threshold_folds_and_below_it_does_not():
    assert dup.find_duplicate(NEW, [EXISTING], judge=lambda n, c: 0.9, threshold=0.9)["identifier"] == "ASK-7"
    assert dup.find_duplicate(NEW, [EXISTING], judge=lambda n, c: 0.89, threshold=0.9) is None


def test_threshold_none_is_off_and_never_calls_jev():
    called = []
    assert dup.find_duplicate(NEW, [EXISTING], judge=lambda n, c: called.append(1) or 1.0, threshold=None) is None
    assert called == []


def test_the_shipped_threshold_is_off_until_a_measured_number_replaces_it():
    assert dup.THRESHOLD is None


def test_a_jev_error_files_as_usual_and_is_loud(capsys):
    def boom(n, c):
        raise RuntimeError("HTTP 422")
    assert dup.find_duplicate(NEW, [EXISTING], judge=boom, threshold=0.5) is None
    assert "HTTP 422" in capsys.readouterr().err


def test_one_failing_pair_does_not_hide_a_real_duplicate_next_to_it():
    other = {**EXISTING, "id": "uuid-9", "identifier": "ASK-9"}

    def judge(n, c):
        if c["identifier"] == "ASK-9":
            raise RuntimeError("x")
        return 0.95
    assert dup.find_duplicate(NEW, [other, EXISTING], judge=judge, threshold=0.9)["identifier"] == "ASK-7"


def test_an_empty_jev_answer_raises_and_is_never_read_as_no():
    with pytest.raises(RuntimeError):
        dup.p_duplicate({"answers": {}})
    with pytest.raises(RuntimeError):
        dup.p_duplicate({})


def test_a_422_raises_instead_of_retrying(monkeypatch):
    calls = []

    def fake_open(req, timeout=0):
        calls.append(1)
        raise urllib.error.HTTPError("u", 422, "bad", {}, io.BytesIO(b"nope"))
    monkeypatch.setattr(dup.urllib.request, "urlopen", fake_open)
    with pytest.raises(RuntimeError, match="422"):
        dup.post_pair(NEW, EXISTING, "k")
    assert calls == [1]


def test_the_request_pins_the_model():
    seen = {}

    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_open(req, timeout=0):
        seen["body"] = json.loads(req.data)
        return R(b'{"answers": {"dup": {"noul": 0.5}}}')
    import unittest.mock as um
    with um.patch.object(dup.urllib.request, "urlopen", fake_open):
        assert dup.p_duplicate(dup.post_pair(NEW, EXISTING, "k")) == 0.5
    assert seen["body"]["model"] == "jev-1.13.0"


# --- the wiring: alert-to-linear files, or folds ------------------------------

class PoolLinear(base.FakeLinear):
    """FakeLinear that also answers the candidate-pool query with one open ticket."""

    def __init__(self, pool=None, comment_fails=False):
        super().__init__()
        self.pool = [EXISTING] if pool is None else pool
        self.comment_fails = comment_fails
        self.comment_bodies = []
        self.pool_queries = 0

    def graphql(self, query, variables):
        if "issues(filter" in query:
            self.pool_queries += 1
            return {"issues": {"nodes": self.pool}}
        if "commentCreate" in query:
            if self.comment_fails:
                raise RuntimeError("linear down")
            self.comment_bodies.append(variables["input"]["body"])
        return super().graphql(query, variables)


@pytest.fixture
def on(tmp_path, monkeypatch):
    monkeypatch.setattr(atl, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "q.jsonl"))
    d = _load("dup_on", os.path.join(SCRIPTS, "dup_at_filing.py"))
    d.THRESHOLD = 0.9
    monkeypatch.setattr(atl, "_load_dup", lambda: d)
    return d


def _run(fake, monkeypatch):
    monkeypatch.setattr(atl, "_load_linear", lambda: fake)
    return atl.file_alert(MSG, now=1000.0)


def test_a_duplicate_comments_on_the_existing_ticket_and_files_nothing(on, monkeypatch):
    on.judge_pair = lambda n, c: 0.95
    fake = PoolLinear()
    code, line = _run(fake, monkeypatch)
    assert code == atl.EXIT_OK and line.startswith("folded into ASK-7")
    assert fake.created == 0
    assert len(fake.comment_bodies) == 1 and MSG in fake.comment_bodies[0]


def test_the_spillover_row_links_to_the_existing_ticket_but_never_owns_it(on, monkeypatch, capsys):
    on.judge_pair = lambda n, c: 0.95
    monkeypatch.setattr(atl, "_load_linear", lambda: PoolLinear())
    # The REAL producer: main() prints "alert-to-linear: <line>" (a prefix the first
    # version of the anchored regex did not allow, PR #1052 round 2). pytest's own
    # fixture guard is lifted for this one call; Linear and the dup module are stubs.
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    assert atl.main(["alert-to-linear.py", MSG]) == atl.EXIT_OK
    out = capsys.readouterr().out
    assert out.startswith("alert-to-linear: folded into ASK-7"), out
    link = slc.parse_filer_output(0, out, "")
    assert link["state"] == "folded" and link["identifier"] == "ASK-7"
    # The daily check closes only rows that OWN a ticket. A fold owns nothing.
    assert "folded" not in slc.TICKET_STATES and "folded" in slc.LINKED_STATES
    row = {"status": "resolved", "linear": {**link}}
    assert not slc.needs_close(row)


def test_only_a_line_that_starts_with_folded_into_is_a_fold():
    echo = "alert text said folded into ASK-9 somewhere"
    assert slc.parse_filer_output(0, echo, "")["state"] != "folded"


def test_the_source_ticket_a_spillover_row_names_is_not_a_candidate():
    row = {"identifier": "", "title": "spillover sp-1a2b3c4d (major) from ASK-1234: gate is wrong", "description": ""}
    src = {"identifier": "ASK-1234", "title": "unrelated build ticket", "description": "from ASK-1234 work"}
    assert dup.candidate_pairs(row, [src]) == []


def test_a_candidate_in_another_project_is_never_a_fold_target(on, monkeypatch):
    on.judge_pair = lambda n, c: 0.99
    other = {**EXISTING, "project": {"id": "proj-other"}}
    fake = PoolLinear(pool=[other])
    code, line = _run(fake, monkeypatch)
    assert fake.created == 1 and fake.comment_bodies == []


def test_the_waits_charge_the_duplicate_check_only_once_it_can_run():
    assert dup.extra_lock_seconds() == 0                 # shipped off: nobody pays for it
    assert atl.LOCK_WAIT_SECONDS == 30 * 6 and slc.FILER_TIMEOUT_SECONDS == 120
    d = _load("dup_extra", os.path.join(SCRIPTS, "dup_at_filing.py"))
    d.THRESHOLD = 0.9
    assert d.extra_lock_seconds() >= 5 * 30 + d.BUDGET_SECONDS + d.CALL_TIMEOUT_SECONDS


def test_a_spent_time_budget_stops_asking_jev_and_files():
    called = []
    assert dup.find_duplicate(NEW, [EXISTING], judge=lambda n, c: called.append(1) or 1.0,
                              threshold=0.5, budget=-1) is None
    assert called == []


def test_a_transient_vendor_failure_is_one_attempt_not_a_backoff_loop(monkeypatch):
    calls = []

    def fake_open(req, timeout=0):
        calls.append(timeout)
        raise OSError("reset")
    monkeypatch.setattr(dup.urllib.request, "urlopen", fake_open)
    with pytest.raises(RuntimeError):
        dup.post_pair(NEW, EXISTING, "k")
    assert calls == [dup.CALL_TIMEOUT_SECONDS]


def test_below_the_threshold_a_new_ticket_is_filed(on, monkeypatch):
    on.judge_pair = lambda n, c: 0.5
    fake = PoolLinear()
    code, line = _run(fake, monkeypatch)
    assert fake.created == 1 and line.startswith("filed ")


def test_a_jev_failure_files_a_new_ticket(on, monkeypatch):
    def boom(n, c):
        raise RuntimeError("HTTP 422")
    on.judge_pair = boom
    fake = PoolLinear()
    code, line = _run(fake, monkeypatch)
    assert fake.created == 1 and line.startswith("filed ")


def test_a_failed_comment_files_a_new_ticket_rather_than_losing_the_finding(on, monkeypatch):
    on.judge_pair = lambda n, c: 0.99
    fake = PoolLinear(comment_fails=True)
    code, line = _run(fake, monkeypatch)
    assert fake.created == 1 and line.startswith("filed ")


def test_a_pool_fetch_failure_files_a_new_ticket(on, monkeypatch):
    on.judge_pair = lambda n, c: 0.99
    fake = PoolLinear()
    real = fake.graphql

    def graphql(q, v):
        if "issues(filter" in q:
            raise RuntimeError("linear down")
        return real(q, v)
    fake.graphql = graphql
    code, line = _run(fake, monkeypatch)
    assert fake.created == 1


def test_off_by_default_nothing_is_fetched_and_a_ticket_is_filed(tmp_path, monkeypatch):
    monkeypatch.setattr(atl, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "q.jsonl"))
    fake = PoolLinear()
    code, line = _run(fake, monkeypatch)
    assert fake.pool_queries == 0 and fake.created == 1


def test_the_pool_query_asks_for_open_tickets_only():
    qs = dup.pool_queries(NEW, "ASK")
    assert all("completed" in q and "canceled" in q for q in qs)


def test_a_malformed_pool_row_files_as_usual_instead_of_raising():
    assert dup.find_duplicate(NEW, [None], judge=lambda n, c: 1.0, threshold=0.5) is None


def test_a_hit_with_no_issue_id_cannot_be_commented_on_so_a_ticket_is_filed(on, monkeypatch):
    on.judge_pair = lambda n, c: 0.99
    fake = PoolLinear(pool=[{k: v for k, v in EXISTING.items() if k != "id"}])
    code, line = _run(fake, monkeypatch)
    assert fake.created == 1 and fake.comment_bodies == []


def test_a_shared_pr_alone_is_a_candidate_and_two_different_prs_are_not():
    a = {"identifier": "", "title": "q", "description": "PR #812"}
    assert dup.candidate_pairs(a, [{"identifier": "ASK-1", "title": "w", "description": "PR #813"}]) == []

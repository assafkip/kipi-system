"""An approval that was carried to a new head counts at that head, for every gate that asks (ASK-3829).

PR 1839 lost four review rounds because the verdict record keeps the head a model read, and each reader
compared it to the head of a closed order by itself. The record gets carried_head and carried_head_of from
pr-review-agent.sh in the next PR (order ASK-3829-r4h2-writer); these cases hold the readers.
"""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
RECORD = "o_kipi-system__pr-7.verdict.json"


def lib(call, *args):
    """What pr-verdict-lib.sh answers a shell caller."""
    return subprocess.run(["bash", "-c", f'. "$0"; {call}', SCRIPTS / "pr-verdict-lib.sh", *args],
                          capture_output=True, text=True, timeout=120).stdout.strip()


def load(name):
    spec = importlib.util.spec_from_file_location("carried_" + name.replace("-", "_"), SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


A, B, C = "a" * 40, "b" * 40, "c" * 40
CASES = {"no carry": ({}, A), "carried": ({"carried_head": B, "carried_head_of": A}, B),
         "a newer read replaced the head": ({"carried_head": B, "carried_head_of": C}, A),
         "a refusal took the approval back": ({"carried_head": B, "carried_head_of": A, "verdict": "REQUEST CHANGES"}, A),
         "an old record without a head": ({"head_sha": None}, "")}


@pytest.mark.parametrize("name", CASES)
def test_shell_and_python_give_one_answer(tmp_path, name):
    more, want = CASES[name]
    rec = {"verdict": "APPROVE WITH NITS", "usable": True, "head_sha": A, **more}
    (tmp_path / RECORD).write_text(json.dumps(rec))
    assert lib('approved_head_from_record "$1"', tmp_path / RECORD) == want
    waits = load("approved_waits")
    assert waits.approval_head(rec) == want
    assert [h for h in (A, B, C) if waits.approved_at(rec, h)] == ([want] if want and "refusal" not in name else [])


def test_the_gate_opens_at_the_carried_head_and_no_other(tmp_path):
    (tmp_path / RECORD).write_text(json.dumps({"verdict": "APPROVE", "usable": True, "head_sha": A, "carried_head": B, "carried_head_of": A}))
    gate = 'rework_gate "$(verdict_from_record "$1")" "" "$(approved_head_from_record "$1")" "$2" >/dev/null; echo $?'
    assert [lib(gate, tmp_path / RECORD, h) for h in (B, C, A)] == ["10", "40", "40"]


def test_a_carry_is_no_review_round(tmp_path):
    """linear-worker.sh counts a round when this sum changes."""
    rec, sums = {"verdict": "APPROVE", "usable": True, "head_sha": A, "ts": "1"}, []
    for more in ({}, {"carried_head": B, "carried_head_of": A}, {"ts": "2"}):
        (tmp_path / RECORD).write_text(json.dumps({**rec, **more}))
        sums.append(lib('read_sum_from_record "$1"', tmp_path / RECORD))
    assert sums[0] == sums[1] != sums[2]


def test_the_python_readers_take_a_carried_head(tmp_path, monkeypatch):
    (tmp_path / RECORD).write_text(json.dumps({"pr": 7, "verdict": "APPROVE", "usable": True, "usable_round": 3, "head_sha": A,
                                               "carried_head": B, "carried_head_of": A}))
    slug, ladder = "o/kipi-system", load("cap-ladder")
    monkeypatch.setattr(ladder, "REVIEWS", tmp_path)
    monkeypatch.setattr(ladder, "counted_rounds", lambda *a: 3)
    assert [ladder.head_read(slug, h) for h in (B, C)] == [True, False]
    assert [ladder.head_approved(slug, h) for h in (B, C)] == [True, False]
    assert ladder.review_sigs(slug, 7, tmp_path, B) == []
    assert ladder.review_sigs(slug, 7, tmp_path, C) == [f"approvedmoved:{slug}#7@{C}"]
    push = load("prepush-approved-head")
    assert [push.approved_records(tmp_path, slug, h, ("APPROVE",)) for h in (B, C)] == [[7], []]


def test_a_seat_that_refuses_a_carried_head_takes_the_approval_back(tmp_path):
    (tmp_path / "codex").mkdir()
    (tmp_path / RECORD).write_text(json.dumps({"verdict": "APPROVE", "usable": True, "head_sha": A, "carried_from": 1356, "carried_head": B, "carried_head_of": A}))
    (tmp_path / "codex" / RECORD).write_text(json.dumps({"verdict": "BLOCK", "usable": True, "head_sha": B, "review": "r.md"}))
    call = f'. "$1"; risk_hold() {{ return 1; }}; OUT_DIR="$2"; REVIEW_SLUG=o/kipi-system; PR=7; POST=0; risk_demote {B}'
    lib(call, SCRIPTS / "review-risk-lib.sh", tmp_path)
    after = json.loads((tmp_path / RECORD).read_text())
    assert (after["verdict"], after["head_sha"]) == ("BLOCK", B), "the refusal is about the carried head"
    assert "carried_head" not in after and after["carried_from"] == 1356, "that is cap-ladder.py's field, the PR this one follows"


def test_every_gate_in_shell_asks_the_shared_rule():
    """Each direct read of head_sha is named here with its reason; a new one has to be added on purpose."""
    direct = {name: [line.strip() for line in (SCRIPTS / name).read_text().splitlines()
                     if "head_sha_from_record" in line and not line.lstrip().startswith("#")]
              for name in ("linear-worker.sh", "converge.sh", "rearm-degraded-approvals.sh")}
    # The confirm question starts at the head a model read, as the reviewer's own does.
    # converge.sh looks for a receipt, and a receipt names the commit that was read.
    assert direct == {"linear-worker.sh": ['approved="$(head_sha_from_record "$rec")"'], "converge.sh": ['receipt_confirm_origin "$probe" "$(head_sha_from_record "$record")" "$record" "$pr"'],
                      "rearm-degraded-approvals.sh": []}

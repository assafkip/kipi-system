#!/usr/bin/env python3
"""cap-ladder.py takes a ticket whose three redrafts are spent, and its last rung ends it (ASK-3829).

The marker text comes from the real linear-dor-drafter.py; the world is test_cap_ladder.py's.
Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_redraft_cap.py
"""
from __future__ import annotations

import datetime
import importlib.util
import json
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


C = load("test_cap_ladder_cases", HERE / "test_cap_ladder.py")
D = load("dor_drafter", HERE.parent / "linear-dor-drafter.py")
AT = datetime.datetime(2026, 11, 9, 4, 40, tzinfo=datetime.timezone.utc)
ASKED = "The founder's own words.\n\n## Definition of Ready\n\nold\n"


def spent(body: str = "draft 3", said: str = "no test named") -> str:
    return D.rebuild_description(ASKED, body, D.REDRAFT_CAP, terminal=True, cause=said)


def play(runs: int = 1, desc: str = "", labels=("needs-scope",), state: str = "backlog", fail: str = "",
         args=("--apply",), same: bool = False, ends_at: int = 99, **facts) -> list:
    """ASK-2 with no attempts cap, a run every 2 h. After a run that hands a draft back, the drafter
    writes it and the worker refuses it again; `same`: every draft is refused, so the old text comes back;
    ASK-50, a blocker, is Done from run `ends_at` on.
    Per run: (lines, drafts, description, Linear writes, failures it reports)."""
    out, drafts = [], 0
    with tempfile.TemporaryDirectory() as td:
        env = C.make_world(Path(td))
        env["CAP_LADDER_LINEAR_FAIL"] = fail
        board, writes = Path(env["CAP_LADDER_LINEAR_FIXTURE"]), Path(env["CAP_LADDER_LINEAR_LOG"])
        t = {"state_type": state, "labels": ["owner:sana", *labels], "project": "kipi-system",
             "title": "t", "description": desc or spent()}
        for i in range(runs):
            blocker = dict(t, state_type="completed" if i >= ends_at else "backlog", labels=["owner:sana"])
            board.write_text(json.dumps({"ASK-2": t, "ASK-50": blocker}))
            C.reset(env)
            C.world(env, **{"o/r": [], **facts})
            writes.write_text("")
            env["CAP_LADDER_NOW"] = (AT + datetime.timedelta(hours=2 * i)).isoformat()
            text = C.ladder(env, *args)
            did = [json.loads(x) for x in writes.read_text().splitlines()]
            for w in did:
                if w["op"] == "describe":
                    t["description"] = w["text"]
                if w["op"] == "state":
                    t["state_type"] = w["type"]
            handed = t["description"]
            if D.redraft_state(handed) == (D.REDRAFT_CAP - 1, False):
                drafts += 1
                t["description"] = spent() if same else D.rebuild_description(
                    handed, f"draft of run {i}", D.REDRAFT_CAP, terminal=True, cause="no test named")
            out.append((" ".join(x for x in text.splitlines() if "ASK-2" in x), drafts, handed, did,
                        int((re.findall(r"job-effect: .* failed=(\d+)", text) or ["-1"])[-1])))
    return out


def quiet(got: list) -> bool:
    return all(not row[3] and "rung 1 (" not in row[0] for row in got)


def main() -> int:
    print("test_cap_ladder_redraft_cap.py")
    check = C.check
    got = play(runs=14, fable={"ASK-2": [C.CLOSE_ANSWER]})
    said = " ".join(row[0] for row in got)
    check("a ticket with its redrafts spent takes rungs 1 to 4",
          [n for n in (1, 2, 3, 4) if f"rung {n} (" in said] == [1, 2, 3, 4], said[-900:])
    ends = [i for i, row in enumerate(got) if any(w["op"] == "state" and w["type"] == "canceled" for w in row[3])]
    check(f"its last rung ends it, once (runs {ends})", len(ends) == 1, got[-1][0])
    check(f"one draft per rung, never three, and none for the ticket it cancels ({got[-1][1]})",
          bool(ends) and got[-1][1] == ends[0] and "Redraft cap reached" in got[-1][2], said[-900:])
    first = got[0][2]
    check("the rung hands one draft back and keeps the words above and in the section",
          D.redraft_state(first) == (D.REDRAFT_CAP - 1, False) and first.startswith("The founder's own words.")
          and "draft 3" in first, first)
    check("the spent text is not left on a ticket that has a draft again", "**Next step:**" not in first, first)
    held = D.rebuild_description(ASKED, "b", 2, unwritten="no command")
    held = D.one_more_draft(D.rebuild_description(held, "b", 3, terminal=True, unwritten="no Files line"))
    check("the extra draft hears why the last one was refused",
          D.redraft_state(held) == (2, False) and D._marker(held).group(4) == "no Files line", held)

    got = play(runs=8, same=True, fable={"ASK-2": [C.CLOSE_ANSWER]})
    check("drafts that are all refused bring the same text back, and the ticket still ends",
          any(w["op"] == "state" for row in got for w in row[3]), [row[0] for row in got])

    got = play(runs=12, ends_at=10, fable={"ASK-2": [C.RCA + "DECISION: BLOCKED-ON ASK-50\n"]})
    gave = [i for i, row in enumerate(got) if any(w["op"] == "describe" for w in row[3])]
    check(f"a hold is not ended by the ladder's own write; its draft comes when the blocker closes ({gave})",
          gave == [0, 1, 2, 3, 4, 5, 10], [row[0] for row in got[6:]])

    got = play(runs=3, fail="describe")
    check("and each run reports that failure", [row[4] for row in got] == [1, 1, 1], [row[4] for row in got])
    check("a write Linear did not take spends one rung, not one each run",
          sum("rung 1 (" in row[0] and "taken" in row[0] for row in got) == 1
          and not any("rung 2 (" in row[0] and "taken" in row[0] for row in got), [row[0] for row in got])

    pr = {"number": 7, "title": "x (ASK-2)", "headRefName": "sana/ASK-2-part", "headRefOid": "a" * 40,
          "state": "OPEN", "baseRefName": "main", "mergeable": "MERGEABLE", "statusCheckRollup": []}
    got = play(runs=2, **{"o/r": [pr]})
    check("a ticket with an open PR is not taken: that PR has its own end", quiet(got), [row[0] for row in got])
    got = play(runs=2, **{"o/r": "down"})
    check("nor while GitHub does not say if a PR is open", quiet(got) and not got[0][0], [row[0] for row in got])
    check("a ticket with drafts left is the drafter's", quiet(play(desc=D.rebuild_description(ASKED, "b", 2))))
    check("without needs-scope nothing holds it", quiet(play(labels=())))
    check("a Done ticket is not taken", quiet(play(state="completed")))
    got = play(args=())
    check("a dry run names the rung and writes nothing", "would take rung 1" in got[0][0] and not got[0][3], got[0][0])
    print(f"\n{'FAIL' if C.FAILS else 'PASS'}: {len(C.FAILS)} failed")
    return 1 if C.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""cap-ladder.py and the review cap: which PRs it sees, and the delta rung (ASK-5788).

Three gaps, each pinned here against the fixture world in test_cap_ladder.py:

1. A PR maps to its ticket from the ASK id in its title when its branch has none.
   PR #885 (sana/fleet-plan-weekly-45, ASK-5782 in the title) was capped and had
   no consumer.
2. A last review round that ends without an approval is a cap. The marker is
   written only when a 4th review is refused, so #909 waited until the
   orchestrator triggered that refusal by hand.
3. A PR approved at the cap whose head then moved (CI went red, PR #892) gets ONE
   delta review with the cap raised by one, never rung 1 and never a hand
   override of KIPI_REVIEW_MAX_ROUNDS. An approval of the current head is no cap.

RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> fails every case below.
Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("test_cap_ladder_cases_rc", str(HERE / "test_cap_ladder.py"))
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)

FAKE_REVIEWER = r'''#!/usr/bin/env python3
import json, os, sys
def _read(path):
    try:
        return open(path).read()
    except OSError:
        return None
# ASK-6627: the raise is a file the ladder writes, with the same row in its own log. The env var
# is gone, so this records what the REVIEWER would read at the moment it is called.
_raise = _read(os.environ["CAP_LADDER_REVIEWS"] + "/.round-raise-o_r-pr-10")
_log = _read(os.path.join(os.path.dirname(os.environ["CAP_LADDER_STATE"]), "raises.jsonl"))
open(os.environ["W"] + "/reviewer.log", "a").write(json.dumps(
    {"argv": sys.argv[1:], "max_rounds": os.environ.get("KIPI_REVIEW_MAX_ROUNDS"),
     "raise": json.loads(_raise) if _raise else None,
     "ladder_rows": [json.loads(l) for l in (_log or "").splitlines() if l.strip()],
     "api_keys": os.environ.get("KIPI_FLEET_API_KEYS"),
     "route_seat": os.environ.get("KIPI_ROUTE_SEAT")}) + "\n")
'''


def world(td: str) -> dict:
    env = T.make_world(Path(td))
    rv = Path(td) / "bin/reviewer"
    rv.write_text(FAKE_REVIEWER)
    rv.chmod(0o755)
    env["CAP_LADDER_REVIEWER"] = f"{sys.executable} {rv}"
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "kipi-system", "path": td}])
    (Path(td) / "reviews").mkdir(exist_ok=True)
    return env


def record(env: dict, pr: int, round_: int, verdict: str, head: str, blips: int = 0) -> None:
    """The record pr-review-agent.sh writes: `round` counts blips, `usable_round` does not."""
    (Path(env["CAP_LADDER_REVIEWS"]) / f"o_r__pr-{pr}.verdict.json").write_text(json.dumps(
        {"pr": pr, "verdict": verdict, "usable": True, "round": round_ + blips, "usable_round": round_,
         "head_sha": head}))


def _last_rung(env: dict) -> dict:
    try:
        st = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
    except (OSError, ValueError):
        return {}
    rows = [r for row in st.values() if isinstance(row, dict) for r in (row.get("history") or [])]
    return rows[-1] if rows else {}


def closed(env: dict, pr: int) -> bool:
    """The rung took PR `pr`. Since ASK-7787 it keeps the PR open (never `pr close`) and
    records it in the rung's history row, so that row is the evidence, not a close."""
    if any(c[:2] == ["pr", "close"] for c in T.log(env, "gh")):
        return False
    return _last_rung(env).get("pr") == pr


def case_title_mapping() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        T.world(env, **{"o/r": [{"number": 20, "headRefName": "fix/weekly-45", "headRefOid": "a" * 40,
                                 "title": "Weekly cap (ASK-2)", "baseRefName": "main", "url": "u/20",
                                 "state": "OPEN"}], "branches": {"fix/weekly-45": 2}})
        (Path(env["CAP_LADDER_REVIEWS"]) / ".round-cap-o_r-pr-20").write_text("")
        out = T.ladder(env, "--apply")
        gh = T.log(env, "gh")
        T.check("title: a capped PR with no ASK id in its branch climbs by the ASK id in its title",
                "ASK-2: rung 1" in out and closed(env, 20), out)
        T.check("title: it continues on its own branch, not a sana/ask-2 that does not exist (kept PR)",
                _last_rung(env).get("branch") == "fix/weekly-45"
                and not any(c[:2] == ["pr", "create"] for c in gh), (gh, _last_rung(env)))


def case_last_round() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        record(env, 10, 2, "REQUEST CHANGES", "a" * 40)
        T.ladder(env, "--apply")
        T.check("last round: a round-2 REQUEST CHANGES is not a cap", not closed(env, 10), T.log(env, "gh"))
        record(env, 10, 3, "REQUEST CHANGES", "a" * 40)
        out = T.ladder(env, "--apply")
        T.check("last round: round 3 ended REQUEST CHANGES with no marker is a cap (rung 1)",
                "ASK-1: rung 1" in out and closed(env, 10), out)
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        record(env, 10, 1, "REQUEST CHANGES", "a" * 40, blips=2)   # PR #913 round 1, finding 1
        T.ladder(env, "--apply")
        T.check("last round: two blips and one real review is not round 3", not closed(env, 10), T.log(env, "gh"))


def pr_row(n, branch, title, head="a" * 40):
    return {"number": n, "headRefName": branch, "headRefOid": head, "title": title,
            "baseRefName": "main", "url": f"u/{n}", "state": "OPEN"}


def case_title_precedence() -> None:
    """PR #913 round 1, finding 3: a PR that mentions a capped id never shadows its own PR."""
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        T.world(env, **{"o/r": [pr_row(20, "docs/notes", "docs: note the ASK-1 cap"),
                                pr_row(10, "sana/ask-1", "fix (ASK-1)")]})
        T.led(env, "record-capout", "ASK-1", "capped")
        T.ladder(env, "--apply")
        T.check("title: the ticket's own sana/ask-1 PR is closed, never the PR that mentions it",
                closed(env, 10) and not closed(env, 20), T.log(env, "gh"))
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        T.world(env, **{"o/r": [pr_row(20, "docs/notes", "docs: note the ASK-2 cap")]})
        T.led(env, "record-capout", "ASK-2", "capped")
        T.ladder(env, "--apply")
        T.check("title: a ticket-only cap never closes a title-mapped PR", not closed(env, 20), T.log(env, "gh"))
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        T.world(env, **{"o/r": [pr_row(20, "fix/x", "revert the ASK-456 fix for ASK-2")]})
        (Path(env["CAP_LADDER_REVIEWS"]) / ".round-cap-o_r-pr-20").write_text("")
        T.ladder(env, "--apply")
        T.check("title: two ASK ids map to no ticket", not closed(env, 20), T.log(env, "gh"))


def case_upper_case_lane() -> None:
    """PR #913 round 2, finding 1: sana/ASK-1 continues on sana/ASK-1, never sana/ask-1."""
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        T.world(env, **{"o/r": [pr_row(10, "sana/ASK-1", "fix (ASK-1)")], "branches": {"sana/ASK-1": 2}})
        T.led(env, "record-capout", "ASK-1", "capped")
        out = T.ladder(env, "--apply")
        gh = T.log(env, "gh")
        T.check("upper case: the rung keeps the PR on its own branch spelling",
                closed(env, 10) and _last_rung(env).get("branch") == "sana/ASK-1"
                and not any(c[:2] == ["pr", "create"] for c in gh), (out, gh))


def case_approved_head() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        record(env, 10, 3, "APPROVE WITH NITS", "a" * 40)
        (Path(env["CAP_LADDER_REVIEWS"]) / ".round-cap-o_r-pr-10").write_text("")
        out = T.ladder(env, "--apply")
        T.check("approved: a marker over an approval of the current head climbs nothing",
                not closed(env, 10) and not T.log(env, "fable") and not T.log(env, "reviewer"), out)


def case_delta_rung() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        record(env, 10, 3, "APPROVE", "c" * 40)          # approved, then a CI-fix commit moved the head
        out = T.ladder(env, "--apply")
        rv = T.log(env, "reviewer")
        T.check("delta: approved at the cap, then moved, runs ONE review with a one-shot ladder raise, no env",
                len(rv) == 1 and rv[0]["max_rounds"] is None
                and (rv[0]["raise"] or {}).get("by") == "cap-ladder.py" and "allow_round" not in rv[0]["raise"]
                and rv[0]["ladder_rows"] == [rv[0]["raise"]] and rv[0]["api_keys"] == "0"
                and rv[0]["argv"][:1] == ["10"] and "--post" in rv[0]["argv"]
                and rv[0]["argv"][rv[0]["argv"].index("--issue") + 1] == "ASK-1", (out, rv))
        T.check("delta: no RCA, no close, no rung spent",
                not closed(env, 10) and not T.log(env, "fable")
                and int((json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}).get("rung", 0)) == 0,
                out)
        T.at(env, 1)
        T.reset(env)
        (Path(td) / "reviewer.log").unlink()
        out = T.ladder(env, "--apply")
        T.check("delta: one per PR; a later moved head after it takes rung 1",
                not T.log(env, "reviewer") and "ASK-1: rung 1" in out and closed(env, 10), out)
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        rv = Path(td) / "bin/reviewer"
        rv.write_text(FAKE_REVIEWER + "sys.exit(1)\n")     # PR #913 round 1 finding 2, round 2 minor 2
        record(env, 10, 3, "APPROVE", "c" * 40)
        T.ladder(env, "--apply")
        T.at(env, 1)
        T.ladder(env, "--apply")
        T.check("delta: a review that never ran (rc 1) does not spend the one shot",
                len(T.log(env, "reviewer")) == 2 and not closed(env, 10), T.log(env, "gh"))


def case_owns_title() -> None:
    spec = importlib.util.spec_from_file_location("cl_rc", str(T.LADDER))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "pr-reviews").mkdir()
        (Path(td) / "linear-worker-attempts.json").write_text(json.dumps({"ASK-1": {"capout": True}}))
        got = {
            "title on a human branch": m.ladder_owns("o/r", 3, "fix/thing", td, title="x (ASK-1)"),
            "no id anywhere": m.ladder_owns("o/r", 3, "fix/thing", td, title="x"),
            "lane branch, title id": m.ladder_owns("o/r", 3, "sana/ask-1-slug", td, title="x (ASK-1)"),
            "upper-case lane branch": m.ladder_owns("o/r", 3, "sana/ASK-1-slug", td, title="x (ASK-1)"),
        }
    # PR #982 round 1, major 1: a capped sana/<id>-<suffix> PR is the ladder's (any
    # case), since rungs 1-3 act on it; a ticket capout still never claims a title-mapped PR.
    lanes = ("lane branch, title id", "upper-case lane branch")
    T.check("ladder_owns: a ticket capout never makes a title-mapped PR the ladder's; a capped suffix lane is",
            not any(v for k, v in got.items() if k not in lanes)
            and all(got[k].startswith("cap-ladder owns it: ASK-1 holds capout") for k in lanes), got)
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "pr-reviews").mkdir()
        (Path(td) / "linear-worker-attempts.json").write_text("{}")
        (Path(td) / "pr-reviews" / ".round-cap-o_r-pr-3").write_text("")
        own = m.ladder_owns("o/r", 3, "fix/thing", td, title="x (ASK-1)")
        lane = m.ladder_owns("o/r", 3, "sana/ASK-1-rows", td, title="x (ASK-1)")
    T.check("ladder_owns: a title-mapped PR with its own review cap is the ladder's", bool(own), own)
    T.check("ladder_owns: an upper-case lane branch is a lane, owned on its own review cap (PR #982 r1)",
            lane.startswith("cap-ladder owns it: ASK-1 holds reviewcap"), lane)


PENDING = [{"__typename": "CheckRun", "name": "validate", "status": "IN_PROGRESS", "conclusion": ""},
           {"__typename": "StatusContext", "context": "kipi/reviewer-approved", "state": "PENDING"}]
GREEN = [{"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": "SUCCESS"}]
RED = [{"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": "FAILURE"}]


def case_approved_waits_on_ci() -> None:
    """ASK-3866: a capped PR approved at its CURRENT head, no conflict, CI pending or green,
    waits on GitHub. kipi-system #1304 was approved at its head with auto-merge armed and
    still went to a close; rung 1 here closed it too. RED ON MAIN: the first two checks.
    The controls (CI red, head moved, conflict) keep today's close, so each kept state
    still has its exit."""
    def run(rollup, head="a" * 40, mergeable="MERGEABLE", ticket=None):
        with tempfile.TemporaryDirectory() as td:
            env = world(td)
            T.world(env, **{"o/r": [dict(pr_row(10, "sana/ask-1", "fix (ASK-1)"),
                                         statusCheckRollup=rollup, mergeable=mergeable, isDraft=False)]})
            record(env, 10, 2, "APPROVE", head)
            T.led(env, "record-capout", "ASK-1", "capped")
            if ticket:
                T.edit_ticket(env, "ASK-1", state_type=ticket)
            out = T.ladder(env, "--apply")
            return out, closed(env, 10)
    out, shut = run(PENDING)
    T.check("approved waits: CI pending at an approved head is never closed on a rung, and says why",
            not shut and "PR #10 waits on GitHub: approved at its head aaaaaaaa" in out
            and "waiting on CI to finish" in out, out)
    out, shut = run(GREEN, ticket="canceled")
    T.check("approved waits: a canceled ticket's approved, green PR is kept for GitHub, not closed",
            not shut and "waiting on GitHub to merge it" in out, out)
    out, shut = run(RED)
    T.check("approved waits control: CI red keeps today's close", shut, out)
    out, shut = run(PENDING, head="c" * 40, ticket="started")
    T.check("approved waits control: an approval of an older head is no wait", "waits on GitHub" not in out, out)
    out, shut = run(RED, mergeable="CONFLICTING")
    T.check("approved waits control: a conflict with CI finished keeps today's close", shut, out)


# The real shape of kipi-system #1356 at head e9e6e3a8 on 2026-12-21 (gh api
# commits/<sha>/statuses and its statusCheckRollup): CI green, the gate held by the
# risk hold over an APPROVE record, the second seat's own slot failing.
HELD_1356 = [
    {"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": "SUCCESS"},
    {"__typename": "CheckRun", "name": "verify", "status": "COMPLETED", "conclusion": "SUCCESS"},
    {"__typename": "StatusContext", "context": "kipi/codex-approved", "state": "FAILURE",
     "description": "DEGRADED (codex down, Opus fallback): REQUEST CHANGES"},
    {"__typename": "StatusContext", "context": "kipi/reviewer-approved", "state": "PENDING",
     "description": "risk hold (high autonomous_loop,billing,launchd,linear_writers: no second seat on this head and no li): APPROVE"},
]
CAP_PENDING = [dict(GREEN[0]), {"__typename": "StatusContext", "context": "kipi/reviewer-approved", "state": "PENDING",
                                "description": "review cap reached (3); cap-ladder.py takes this PR"}]


def case_kept_line_is_read() -> None:
    """ASK-7787: the kept line names what the PR really waits on, read from its state.
    RED ON MAIN: #1356's shape read "PR #10 waits on GitHub: ... (CI green)"."""
    def run(rollup, auto=None):
        with tempfile.TemporaryDirectory() as td:
            env = world(td)
            row = dict(pr_row(10, "sana/ask-1", "fix (ASK-1)"), statusCheckRollup=rollup,
                       mergeable="MERGEABLE", isDraft=False, autoMergeRequest=auto)
            T.world(env, **{"o/r": [row]})
            record(env, 10, 2, "APPROVE", "a" * 40)
            T.led(env, "record-capout", "ASK-1", "capped")
            return T.ladder(env, "--apply")
    out = run(HELD_1356)
    T.check("kept line: a risk-held head says the fleet holds it, not GitHub",
            "PR #10 is held by the fleet:" in out and "risk-hold second seat" in out
            and "waits on GitHub" not in out, out)
    out = run(GREEN)
    T.check("kept line: green, auto-merge not armed, says so", "CI green, auto-merge not armed" in out, out)
    out = run(GREEN, auto={"mergeMethod": "SQUASH"})
    T.check("kept line: green, auto-merge armed, says so", "CI green, auto-merge armed" in out, out)
    out = run(PENDING)
    T.check("kept line: pending CI names the running check", "waiting on CI to finish (validate)" in out, out)
    out = run(CAP_PENDING)
    T.check("kept line control: a cap's pending is not a risk hold", "is held by the fleet" not in out, out)


def case_seat_rounds() -> None:
    """Only rounds a tools seat actually answered spend the cap."""
    spec = importlib.util.spec_from_file_location(
        "review_rounds_seat_caps", str(T.SCRIPTS / "review-rounds.py"))
    rr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rr)
    round_counts = getattr(rr, "round_counts", None)
    strike = getattr(rr, "strike", None)

    slug = "assafkip/kipi-system"
    histories = [
        {"issue": "ASK-7814", "branch": "sana/ask-7814-base-red", "pr": 1482,
         "heads": ["56c3879d5", "9e5ff1a6e", "90222fcc4", "fce0a650e"]},
        {"issue": "ASK-7444", "branch": "sana/ask-7444-waits", "pr": 1489,
         "heads": ["518e1e549", "0babdd8ff", "02adce16b", "27b6b1535"]},
        {"issue": "ASK-7789", "branch": "sana/ask-7789-one-decision", "pr": 1479,
         "heads": ["a77890001", "a77890002", "a77890003", "a77890004", "a77890005", "a77890006"]},
    ]

    def review_text(findings: list) -> str:
        return ("VERDICT: REQUEST CHANGES\nFINDINGS:\nseverity|file|line|what\n"
                + "".join(f"{line}\n" for line in findings) + "END FINDINGS\n")

    def write_ledger(d: Path, rows: list) -> None:
        (d / ".work-rounds.jsonl").write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))

    def build(d: Path, seat: str = "") -> list:
        items = []
        for history in histories:
            for n, head in enumerate(history["heads"], 1):
                review = f"{history['issue'].lower()}-round-{n}.md"
                finding = f"major|FILE.txt|1|synthetic finding {history['issue']} round {n}"
                (d / review).write_text(review_text([finding]))
                for failed in ("codex-primary", "codex-secondary"):
                    (d / f"{review}.{failed}-failed").write_text("")
                row = {"slug": slug, "pr": history["pr"], "issue": history["issue"],
                       "branch": history["branch"], "review": review, "head": head}
                if seat:
                    row["seat"] = seat
                items.append({**history, "round": n, "review": review,
                              "head": head, "finding": finding, "row": row})
        write_ledger(d, [item["row"] for item in items])
        return items

    def spends(d: Path, slug_: str, review: str, row: dict):
        if not callable(round_counts):
            return None
        try:
            return bool(round_counts(str(d), slug_, str(review), row))
        except Exception as exc:
            return exc

    def work_count(d: Path, slug_: str, issue: str, branch: str):
        if not callable(round_counts):
            return None
        try:
            return rr.count(str(d), slug_, issue, branch)
        except Exception as exc:
            return exc

    def apply_strike(d: Path, slug_: str, pr: int, review: str, head: str,
                     finding: str, evidence: str) -> bool:
        if not callable(strike):
            return False
        try:
            strike(str(d), slug_, pr, review, head, finding, evidence)
            return True
        except Exception:
            return False

    def cli_counts(d: Path, slug_: str, review: str):
        if not callable(round_counts):
            return None
        try:
            proc = subprocess.run(
                [sys.executable, str(T.SCRIPTS / "review-rounds.py"), "counts",
                 "--dir", str(d), "--slug", slug_, "--review", str(review)],
                capture_output=True, text=True, timeout=20)
            if proc.returncode == 0 and proc.stdout.strip() in ("0", "1"):
                return int(proc.stdout.strip())
        except Exception:
            pass
        return None

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        items = build(d)
        for history in histories:
            got = work_count(d, slug, history["issue"], history["branch"])
            T.check(f"seat rounds: {history['issue']} Kimi history spends no capped rounds",
                    got == 0, got)
        first = items[0]
        T.check("seat rounds: the counts CLI prints 0 for a Kimi round with no seat row",
                cli_counts(d, slug, first["review"]) == 0,
                cli_counts(d, slug, first["review"]))

        items = build(d, seat="claude-opus-5-6")
        for history in histories:
            want = 6 if history["issue"] == "ASK-7789" else 4
            got = work_count(d, slug, history["issue"], history["branch"])
            T.check(f"seat rounds: {history['issue']} Opus control counts {want} rounds",
                    got == want, got)

        unnamed = "unnamed-seat.md"
        (d / unnamed).write_text(review_text(["major|FILE.txt|1|synthetic unnamed seat"]))
        plain_row = {"slug": slug, "pr": 1, "review": unnamed}
        T.check("seat rounds: a row with no seat and no failed files counts",
                spends(d, slug, unnamed, plain_row) is True,
                spends(d, slug, unnamed, plain_row))

        claude_answered = "claude-answered.md"
        (d / claude_answered).write_text(review_text(["major|FILE.txt|1|synthetic Claude answer"]))
        for failed in ("codex-primary", "codex-secondary"):
            (d / f"{claude_answered}.{failed}-failed").write_text("")
        (d / f"{claude_answered}.bedrock-us.moonshotai.kimi-k3.1-failed").write_text("")
        T.check("seat rounds: a bedrock failed file means the Claude seat answered, so it counts",
                spends(d, slug, claude_answered, {"slug": slug, "pr": 2, "review": claude_answered}) is True,
                spends(d, slug, claude_answered, {"slug": slug, "pr": 2, "review": claude_answered}))

        one_failed = "one-failed-seat.md"
        (d / one_failed).write_text(review_text(["major|FILE.txt|1|synthetic one failed seat"]))
        (d / f"{one_failed}.codex-primary-failed").write_text("")
        T.check("seat rounds: one failed seat file is not the two-file Kimi proof, so it counts",
                spends(d, slug, one_failed, {"slug": slug, "pr": 3, "review": one_failed}) is True,
                spends(d, slug, one_failed, {"slug": slug, "pr": 3, "review": one_failed}))

        T.check("seat rounds: no review file at all leaves the unnamed seat counting",
                spends(d, slug, "missing-review.md", {"slug": slug, "pr": 4,
                                                      "review": "missing-review.md"}) is True,
                spends(d, slug, "missing-review.md", {"slug": slug, "pr": 4,
                                                      "review": "missing-review.md"}))
        T.check("seat rounds: the counts CLI prints 1 for an unnamed seat",
                cli_counts(d, slug, unnamed) == 1, cli_counts(d, slug, unnamed))

        seat_checks = [
            ("tools true", {"tools": True}, True),
            ("tools false with a text-only job", {"tools": False, "needs_tools": False}, True),
            ("tools false with no text-only declaration", {"tools": False}, False),
            ("tools false with tools still needed", {"tools": False, "needs_tools": True}, False),
            ("bedrock seat has no tools", {"seat": "bedrock:us.moonshotai.kimi-k3.1"}, False),
            ("codex seat has tools", {"seat": "codex:primary"}, True),
            ("a gpt seat has tools", {"seat": "gpt-5.2"}, True),
        ]
        for label, fields, want in seat_checks:
            row = {"slug": slug, "pr": 5, "review": unnamed, **fields}
            T.check(f"seat rounds: {label}", spends(d, slug, unnamed, row) is want,
                    spends(d, slug, unnamed, row))

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        items = build(d, seat="claude-opus-5-6")

        def item(issue: str, round_: int) -> dict:
            return next(x for x in items if x["issue"] == issue and x["round"] == round_)

        r4, r5, r6 = (item("ASK-7789", n) for n in (4, 5, 6))
        T.check("seat rounds: the 1479 Opus history starts at six counted rounds",
                work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision") == 6,
                work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision"))

        ledger = d / ".work-rounds.jsonl"
        before = len(ledger.read_text().splitlines())
        ok4 = apply_strike(d, slug, r4["pr"], r4["review"], r4["head"],
                           r4["finding"], "synthetic evidence 1479 round 4")
        middle = len(ledger.read_text().splitlines())
        ok4_again = apply_strike(d, slug, r4["pr"], r4["review"], r4["head"],
                                 r4["finding"], "synthetic evidence 1479 round 4")
        after = len(ledger.read_text().splitlines())
        T.check("seat rounds: striking the same finding twice adds one row only",
                ok4 and ok4_again and middle == before + 1 and after == middle,
                (before, middle, after))
        T.check("seat rounds: the strike is recorded under a struck key",
                any("struck" in json.loads(line) for line in ledger.read_text().splitlines()),
                ledger.read_text())

        ok5 = apply_strike(d, slug, r5["pr"], r5["review"], r5["head"],
                           r5["finding"], "synthetic evidence 1479 round 5")
        got = work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision")
        T.check("seat rounds: striking the only major of rounds 4 and 5 gives both rounds back",
                ok5 and spends(d, slug, r4["review"], r4["row"]) is False
                and spends(d, slug, r5["review"], r5["row"]) is False and got == 4,
                got)

        with ledger.open("a") as fh:
            fh.write(json.dumps({"slug": slug, "pr": 1479, "issue": "ASK-7789",
                                 "branch": "sana/ask-7789-one-decision",
                                 "review": "struck-only.md", "head": "a77890007",
                                 "struck": "synthetic-key"}, sort_keys=True) + "\n")
        got = work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision")
        T.check("seat rounds: count ignores a struck row as a round",
                got == 4, got)

        second_major = "major|FILE.txt|2|synthetic second major ASK-7789 round 6"
        (d / r6["review"]).write_text(review_text([r6["finding"], second_major]))
        ok6 = apply_strike(d, slug, r6["pr"], r6["review"], r6["head"],
                           r6["finding"], "synthetic evidence 1479 round 6 first major")
        T.check("seat rounds: a round with two majors and one struck still counts",
                ok6 and spends(d, slug, r6["review"], r6["row"]) is True
                and work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision") == 4,
                work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision"))
        ok6_second = apply_strike(d, slug, r6["pr"], r6["review"], r6["head"],
                                  second_major, "synthetic evidence 1479 round 6 second major")
        T.check("seat rounds: striking every blocker or major gives the round back",
                ok6_second and spends(d, slug, r6["review"], r6["row"]) is False
                and work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision") == 3,
                work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision"))

    extra = [
        ("chief PR 804 round 1", "assafkip/ask-ai-chief", 804, "ASK-804",
         "sana/ask-804-chief", "804000001"),
        ("kipi-system PR 1429 round 3", "assafkip/kipi-system", 1429, "ASK-1429",
         "sana/ask-1429-round-three", "142900003"),
    ]
    for label, slug_, pr, issue, branch, head in extra:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            review = f"synthetic-{pr}.md"
            finding = f"major|FILE.txt|1|synthetic finding {label}"
            (d / review).write_text(review_text([finding]))
            row = {"slug": slug_, "pr": pr, "issue": issue, "branch": branch,
                   "review": review, "head": head, "seat": "claude-opus-5-6"}
            write_ledger(d, [row])
            before = work_count(d, slug_, issue, branch)
            counts_before = spends(d, slug_, review, row)
            ok = apply_strike(d, slug_, pr, review, head, finding,
                              f"synthetic evidence {label}")
            T.check(f"seat rounds: {label} gives the round back when its only major is struck",
                    before == 1 and counts_before is True and ok
                    and spends(d, slug_, review, row) is False
                    and work_count(d, slug_, issue, branch) == 0,
                    (before, work_count(d, slug_, issue, branch)))

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        review = "minor-only.md"
        finding = "minor|FILE.txt|1|synthetic minor"
        (d / review).write_text(review_text([finding]))
        row = {"slug": slug, "pr": 6, "issue": "ASK-6", "branch": "sana/ask-6-minor",
               "review": review, "head": "6000001", "seat": "claude-opus-5-6"}
        write_ledger(d, [row])
        ok = apply_strike(d, slug, 6, review, "6000001", finding, "synthetic minor evidence")
        T.check("seat rounds: striking a minor alone does not give a round back",
                ok and spends(d, slug, review, row) is True
                and work_count(d, slug, "ASK-6", "sana/ask-6-minor") == 1,
                work_count(d, slug, "ASK-6", "sana/ask-6-minor"))



def pad(short: str) -> str:
    return short + "0" * (40 - len(short))


def add_issue(env: dict, issue: str) -> None:
    p = Path(env["CAP_LADDER_LINEAR_FIXTURE"])
    d = json.loads(p.read_text())
    d[issue] = {"state_type": "started", "labels": ["owner:sana"], "project": "kipi-system",
                "title": f"work {issue}", "description": "d"}
    p.write_text(json.dumps(d))


def put_row(env: dict, issue: str, row: dict) -> None:
    p = Path(env["CAP_LADDER_STATE"])
    p.parent.mkdir(parents=True, exist_ok=True)
    st = json.loads(p.read_text()) if p.exists() else {}
    st[issue] = row
    p.write_text(json.dumps(st))


def state_row(env: dict, issue: str) -> dict:
    p = Path(env["CAP_LADDER_STATE"])
    return (json.loads(p.read_text()).get(issue) or {}) if p.exists() else {}


def report_rows(env: dict) -> list:
    p = Path(env["CAP_LADDER_REPORT"])
    return (json.loads(p.read_text()).get("rows") or []) if p.exists() else []


def kimi_rounds(env: dict, issue: str, branch: str, pr: int, heads: list) -> None:
    """Four reviews by a seat with no tools: both codex seats failed beside each."""
    reviews = Path(env["CAP_LADDER_REVIEWS"])
    rows = []
    for n, short in enumerate(heads, 1):
        name = f"o_r__pr-{pr}-20261222-{n:06d}.md"
        (reviews / name).write_text(
            "VERDICT: REQUEST CHANGES\nFINDINGS:\nseverity|file|line|what\n"
            f"major|FILE.txt|1|synthetic {issue} round {n}\nEND FINDINGS\n")
        for failed in ("codex-primary", "codex-secondary"):
            (reviews / f"{name}.{failed}-failed").write_text("")
        rows.append({"slug": "o/r", "pr": pr, "issue": issue, "branch": branch,
                     "review": name, "head": pad(short)})
    with (reviews / ".work-rounds.jsonl").open("a") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def case_unread_head_before_any_rung() -> None:
    """ASK-7814: four Kimi rounds do not make the marker a cap, and the unread head is reviewed first."""
    branch, issue, pr = "sana/ask-7814-base-red", "ASK-7814", 1482
    head = pad("8ba53e5b3")
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        env["CAP_TEST_UNREAD"] = "1"
        env["CAP_TEST_NO_REWORK"] = "1"
        add_issue(env, issue)
        T.world(env, **{"o/r": [{"number": pr, "headRefName": branch, "headRefOid": head,
                                "title": f"{issue} base red", "baseRefName": "main",
                                "url": f"https://github.com/o/r/pull/{pr}", "state": "OPEN"}],
                        "branches": {branch: 2}, "branch_heads": {branch: head}})
        kimi_rounds(env, issue, branch, pr, ["56c3879d5", "9e5ff1a6e", "90222fcc4", "fce0a650e"])
        reviews = Path(env["CAP_LADDER_REVIEWS"])
        (reviews / f".round-cap-o_r-pr-{pr}").write_text("")
        put_row(env, issue, {"rung": 3, "history": [
            {"rung": 1, "at": "2026-12-21T01:00:00+00:00", "pr": 1447, "branch": branch,
             "head": pad("56c3879d5")},
            {"rung": 2, "at": "2026-12-21T02:00:00+00:00", "pr": pr, "branch": branch,
             "head": pad("9e5ff1a6e")},
            {"rung": 3, "at": "2026-12-21T03:00:00+00:00", "pr": pr, "branch": branch,
             "head": pad("fce0a650e")},
        ]})
        T.led(env, "record-capout", issue, "the attempts cap sends it to the ladder")
        out = T.ladder(env, "--apply")
        rv = T.log(env, "reviewer")
        st = state_row(env, issue)
        T.check("unread head: one review of 8ba53e5b3 starts before any rung, and no rung is spent",
                len(rv) == 1 and rv[0]["argv"][:1] == [str(pr)] and "--post" in rv[0]["argv"]
                and st.get("rung") == 3 and len(st.get("history") or []) == 3
                and "unread head" in out and "no rung spent" in out, (out, rv, st))
        T.check("unread head: the review runs with KIPI_ROUTE_SEAT=claude next to KIPI_FLEET_API_KEYS=0",
                len(rv) == 1 and rv[0].get("route_seat") == "claude" and rv[0].get("api_keys") == "0", rv)
        T.check("unread head: no PR is closed and no ticket is created",
                not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))
                and not any(w.get("op") == "create" for w in T.writes(env)), (T.log(env, "gh"), T.writes(env)))
        spec = importlib.util.spec_from_file_location("cl_unread_caps", T.LADDER)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        try:
            sigs = m.review_sigs("o/r", pr, reviews, head, branch=branch, issue=issue)
        except TypeError:
            sigs = m.review_sigs("o/r", pr, reviews, head)
        T.check("unread head: review_sigs returns [] for a marker over four no-tools rounds",
                sigs == [], sigs)


def ci_world(td: str, unread: bool) -> dict:
    env = world(td)
    branch, issue, pr = "sana/ask-7444-waits", "ASK-7444", 1489
    head = pad("cfa086584")
    add_issue(env, issue)
    T.world(env, **{"o/r": [{"number": pr, "headRefName": branch, "headRefOid": head,
                            "title": f"{issue} waits", "baseRefName": "main",
                            "url": f"https://github.com/o/r/pull/{pr}", "state": "OPEN",
                            "statusCheckRollup": PENDING}],
                    "branches": {branch: 2}, "branch_heads": {branch: head}})
    T.led(env, "record-capout", issue, "capped")
    if unread:
        env["CAP_TEST_UNREAD"] = "1"
    return env


def case_no_rung_while_ci_runs() -> None:
    head = pad("cfa086584")
    with tempfile.TemporaryDirectory() as td:
        env = ci_world(td, unread=False)
        out = T.ladder(env, "--apply")
        T.check("CI running: a read head spends no rung and names the running check",
                f"ASK-7444: PR #1489: a CI check is still running at {head}" in out
                and "no rung is spent, the ladder looks again at its next run" in out
                and not T.log(env, "reviewer") and not state_row(env, "ASK-7444").get("history"), out)
        T.check("CI running: the report records what the PR waits on",
                any(r.get("issue") == "ASK-7444" and "CI" in str(r.get("waiting_on"))
                    for r in report_rows(env)), report_rows(env))
    with tempfile.TemporaryDirectory() as td:
        env = ci_world(td, unread=True)
        out = T.ladder(env, "--apply")
        rv = T.log(env, "reviewer")
        T.check("CI running: an unread head gets its review first, even while CI runs, and no rung",
                len(rv) == 1 and "unread head" in out and "no rung spent" in out
                and "a CI check is still running" not in out
                and not state_row(env, "ASK-7444").get("history"), (out, rv))


def rung_world(td: str) -> dict:
    env = world(td)
    env["CAP_TEST_NO_REWORK"] = "1"
    add_issue(env, "ASK-1")
    T.led(env, "record-capout", "ASK-1", "capped")
    return env


def case_rung_is_per_branch_and_restarts_after_merge() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = rung_world(td)
        put_row(env, "ASK-1", {"rung": 2, "history": [
            {"rung": 1, "at": "2026-11-01T00:00:00+00:00", "pr": 1447,
             "branch": "sana/ask-9-other", "head": "1" * 40},
            {"rung": 2, "at": "2026-11-02T00:00:00+00:00", "pr": 1448,
             "branch": "sana/ask-9-other", "head": "2" * 40},
        ]})
        out = T.ladder(env, "--apply")
        T.check("rung per branch: rungs 1 and 2 on another branch leave this branch at rung 1",
                state_row(env, "ASK-1").get("rung") == 1 and "rung 1 (rca)" in out, out)
    for label, merged_at, want in (("after the last rung", "2026-11-03T00:00:00Z", 1),
                                   ("before the last rung", "2026-11-01T12:00:00Z", 3)):
        with tempfile.TemporaryDirectory() as td:
            env = rung_world(td)
            T.world(env, merged={"o/r": [{"number": 1500, "title": "fix (ASK-1)",
                                          "headRefName": "sana/ask-1", "mergedAt": merged_at}]})
            put_row(env, "ASK-1", {"rung": 2, "history": [
                {"rung": 1, "at": "2026-11-01T00:00:00+00:00", "pr": 10,
                 "branch": "sana/ask-1", "head": "1" * 40},
                {"rung": 2, "at": "2026-11-02T00:00:00+00:00", "pr": 10,
                 "branch": "sana/ask-1", "head": "2" * 40},
            ]})
            out = T.ladder(env, "--apply")
            T.check(f"rung per branch: a merge for the ticket {label} makes the next rung {want}",
                    state_row(env, "ASK-1").get("rung") == want
                    and f"rung {want} (" in out, (out, state_row(env, "ASK-1")))
    with tempfile.TemporaryDirectory() as td:
        env = rung_world(td)
        put_row(env, "ASK-1", {"rung": 2, "rung_reset": {"sana/ask-1": "2026-11-03T00:00:00+00:00"},
                               "history": [
                                   {"rung": 1, "at": "2026-11-01T00:00:00+00:00", "pr": 10,
                                    "branch": "sana/ask-1", "head": "1" * 40},
                                   {"rung": 2, "at": "2026-11-02T00:00:00+00:00", "pr": 10,
                                    "branch": "sana/ask-1", "head": "2" * 40},
                               ]})
        out = T.ladder(env, "--apply")
        T.check("rung per branch: a recorded reset for this branch restarts the count at rung 1",
                state_row(env, "ASK-1").get("rung") == 1 and "rung 1 (" in out,
                (out, state_row(env, "ASK-1")))


def case_unread_head_never_lands() -> None:
    tries = 3                       # DELTA_TRIES
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        env["CAP_TEST_UNREAD"] = "1"
        add_issue(env, "ASK-1")
        T.led(env, "record-capout", "ASK-1", "capped")
        out = ""
        for _ in range(tries):
            out = T.ladder(env, "--apply")
        rv = T.log(env, "reviewer")
        red = [r for r in report_rows(env) if r.get("issue") == "ASK-1" and r.get("red")]
        T.check("unread head never lands: DELTA_TRIES reviews, a red row, no rung",
                len(rv) == tries and red
                and any("review of this head did not land" in str(r.get("note")) for r in red)
                and not state_row(env, "ASK-1").get("history")
                and not state_row(env, "ASK-1").get("rung"), (out, rv, red, state_row(env, "ASK-1")))
        out = T.ladder(env, "--apply")
        T.check("unread head never lands: no fourth review and no rung, the line says so",
                len(T.log(env, "reviewer")) == tries
                and "review of this head did not land" in out
                and "no rung" in out
                and not state_row(env, "ASK-1").get("history"), (out, state_row(env, "ASK-1")))


def case_count_only_asks_matching_rows() -> None:
    """review-rounds count() must not read a review file for a row of another work."""
    spec = importlib.util.spec_from_file_location("review_rounds_count_scope", T.SCRIPTS / "review-rounds.py")
    rr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rr)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        for name in ("match.md", "other.md", "third.md"):
            (d / name).write_text("FINDINGS:\nseverity|file|line|what\n"
                                  f"major|FILE.txt|1|synthetic {name}\nEND FINDINGS\n")
        rows = [
            {"slug": "o/r", "pr": 1, "issue": "ASK-1", "branch": "sana/ask-1",
             "review": "match.md", "head": "a" * 40, "seat": "claude-opus-5-6"},
            {"slug": "o/r", "pr": 2, "issue": "ASK-2", "branch": "sana/ask-2",
             "review": "other.md", "head": "b" * 40, "seat": "claude-opus-5-6"},
            {"slug": "o/r", "pr": 3, "issue": "ASK-3", "branch": "sana/ask-3",
             "review": "third.md", "head": "c" * 40, "seat": "claude-opus-5-6"},
        ]
        (d / ".work-rounds.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        original = rr.round_counts
        asked = []

        def spy(d_, slug_, review, row=None):
            asked.append(Path(str(review)).name)
            return original(d_, slug_, review, row)

        rr.round_counts = spy
        try:
            got = rr.count(str(d), "o/r", "ASK-1", "sana/ask-1")
        finally:
            rr.round_counts = original
        T.check("count asks round_counts only for a row that already matched branch or issue",
                got == 1 and asked == ["match.md"], (got, asked))

def main() -> int:
    print("test_cap_ladder_review_caps.py")
    for case in (case_title_mapping, case_last_round, case_title_precedence, case_upper_case_lane, case_approved_head,
                 case_delta_rung, case_owns_title, case_approved_waits_on_ci,
                 case_kept_line_is_read, case_seat_rounds, case_unread_head_before_any_rung,
                  case_no_rung_while_ci_runs, case_rung_is_per_branch_and_restarts_after_merge,
                  case_unread_head_never_lands, case_count_only_asks_matching_rows):
        case()
    print(f"\n{'FAIL' if T.FAILS else 'PASS'}: {len(T.FAILS)} failed")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

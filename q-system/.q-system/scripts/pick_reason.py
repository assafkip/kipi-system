#!/usr/bin/env python3
"""Why may this ticket be started AGAIN: the one rule for a repeat (ASK-7444-no-repeat).

A ticket whose last run ended without any change is not picked again until something it
depends on changed, and the pick line names that reason. On the night of 2026-12-23 the
fleet made 129 starts on 55 tickets, and nothing at the pick compared a start with the one
before it. RCA: q-system/output/rca/rca-same-ticket-started-again-2026-12-24.md.

decide(last, now) is pure. linear-worker.sh gives it the state it reads at the pick, and
starts_per_ticket.py --rule gives it the states of a past night. One function, so a replay
tests the rule the fleet runs.

THE STATE, one flat dict:
  verdict   the newest usable review: "<verdict>@<reviewed head>@<when>", "" for none
  head      the PR's head; with no open PR the newest commit of the ticket's branch that is
            its own (no merge, not on main), "" for none
  pr        the open PR's number, "" for none
  conflict  the PR's head when it is approved there and does not merge, else ""
  text      a hash of the ticket's own text, "" when the pick did not read it
  handoff   what another actor gave the ticket: a ladder rung, a red check handed back
  at        when the state was taken (epoch seconds)
and, on `last` only, written by attempts-ledger.py:
  halted    True when that run never got an answer from its runner (the machine's fault)
  parked    the label or state the run left it at: the ready pool leaves such a ticket out,
            so a ticket that is back in the pool was taken out of it by somebody
  cleared   True when its attempt count was cleared after that run

THREE ANSWERS. "go": start it, the reason is named. "hold": nothing changed yet, and the
event that is due (a review of the pushed head, a runner that answers) starts it again by
itself. "ladder": nothing is due, so waiting would strand it; the worker hands the ticket to
cap-ladder.py, which gives it another runner or another scope, and that is a change. So no
hold is a cap and none needs a person.

  pick_reason.py pick --ledger <file> --issue <id> --seen <file> [--runner-ok <file>]
prints "<answer>|<why>" on line 1 and the state as JSON on line 2; exit 0, or 2 when it
cannot tell, and then the worker starts the ticket as it did before this rule.
"""
import argparse
import hashlib
import json
import os
import sys
import time

# A halted ticket is tried again this long after its halt when no run has answered since:
# the same hour env-failure-lib.sh counts one fault over. Without it a fleet whose every
# ticket was halted would have nobody left to find out that the runner is back.
PROBE_S = 3600
# review-redrive.py offers an unread head at the next tick (15 min), once per head. After one
# whole beat of cap-ladder.py (2 h) with no verdict, that offer was spent without one.
REVIEW_DUE_S = 2 * 3600


def _short(sha):
    return (sha or "")[:8] or "none"


def decide(last, now, runner_ok=0):
    """(answer, why). Pure: the pick and the replay of a past night both call it."""
    if not last:
        return "go", "first start"
    if last.get("parked"):
        return "go", "it was put at %s and somebody or a re-test took it back out" % last["parked"]
    if last.get("cleared"):
        return "go", "its attempts were given back (cap-ladder.py, or by hand)"
    at = float(now.get("at") or 0)
    age = max(0, at - float(last.get("at") or 0))

    if now.get("handoff") and now["handoff"] != last.get("handoff", ""):
        return "go", "handed back by %s" % now["handoff"]
    if last.get("text") and now.get("text") and last["text"] != now["text"]:
        return "go", "the ticket's text changed"
    if now.get("pr", "") != last.get("pr", "") and last.get("pr"):
        return "go", "PR #%s is no longer its open PR" % last["pr"]
    if now.get("conflict") and now["conflict"] != last.get("conflict", ""):
        return "go", "PR #%s does not merge with main at its head %s" % (now.get("pr"), _short(now["conflict"]))
    if now.get("verdict") and now["verdict"] != last.get("verdict", ""):
        verdict, head = (now["verdict"].split("@") + [""])[:2]
        return "go", "a review it has not answered: %s at %s" % (verdict, _short(head))
    if last.get("halted"):
        if float(runner_ok or 0) > float(last.get("at") or 0):
            return "go", "its last run got no answer from the runner, and a runner has answered since"
        if age >= PROBE_S:
            return "go", "its last run got no answer from the runner an hour ago: one try"
        return "hold", ("its last run got no answer from the runner and none has answered since; the next "
                        "run that gets one, or one hour, starts it again")
    if now.get("head", "") != last.get("head", ""):
        if not now.get("pr"):
            return "go", "its last run saved work at %s and opened no PR: resume it" % _short(now.get("head"))
        why = "the last run pushed %s to PR #%s and nobody has reviewed it" % (_short(now.get("head")), now["pr"])
        if age < REVIEW_DUE_S:
            return "hold", why + "; review-redrive.py starts that review, and its verdict starts the ticket again"
        return "ladder", why + " in two hours"
    return "ladder", ("its last run changed nothing: head %s, the review and the ticket's text are the same"
                      % _short(now.get("head")))


def seen_state(path, text, handoff, at):
    """The state from what next_actor saw: pr, head, gate, verdict, record path, tab separated."""
    with open(path) as fh:
        row = (fh.readline().rstrip("\n").split("\t") + [""] * 5)[:5]
    pr, head, gate, verdict, record = row
    rec = {}
    try:
        with open(record) as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        pass    # a PR reviewed before the record existed: the verdict word is what there is
    return {"pr": pr, "head": head, "conflict": head if gate == "30" else "",
            "verdict": "@".join([verdict, str(rec.get("head_sha") or ""), str(rec.get("ts") or "")]) if verdict else "",
            "text": hashlib.sha256(text.encode()).hexdigest()[:16] if text.strip() else "",
            "handoff": handoff, "at": int(at)}


def handed_back(entry, ladder_state, issue):
    """What the other actors did for this ticket, as one comparable word. The ladder's rungs
    are its own history rows; a red check handed back is ci-redrive.py's claim in the ledger."""
    out = []
    try:
        with open(ladder_state) as fh:
            rows = (json.load(fh).get(issue) or {}).get("history") or []
        if rows:
            out.append("cap-ladder rung %s (%s)" % (rows[-1].get("rung", "?"), len(rows)))
    except (OSError, ValueError, AttributeError):
        pass
    red = sorted(k[len("ci_redrive_"):] for k in entry
                 if k.startswith("ci_redrive_") and not k.startswith(("ci_redrive_head_", "ci_redrive_headrec_")))
    if red:
        out.append("a red check (%s)" % ",".join(red))
    return " and ".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["pick"])
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--issue", required=True)
    ap.add_argument("--seen", required=True)
    ap.add_argument("--runner-ok", default="", help="a file whose age says when a runner last answered")
    ap.add_argument("--ladder-state", default=os.environ.get("CAP_LADDER_STATE")
                    or os.path.expanduser("~/.local/state/kipi/cap-ladder/state.json"))
    a = ap.parse_args(argv)
    try:
        entry = {}
        if os.path.exists(a.ledger):
            with open(a.ledger) as fh:
                entry = json.load(fh).get(a.issue) or {}
        now = seen_state(a.seen, sys.stdin.read(), handed_back(entry, a.ladder_state, a.issue), time.time())
        last = entry.get("last_start") or {}
        now["text"] = now["text"] or last.get("text", "")
        ok = os.path.getmtime(a.runner_ok) if a.runner_ok and os.path.exists(a.runner_ok) else 0
        answer, why = decide(last, now, ok)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        print("pick_reason: cannot tell: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 2
    print("%s|%s" % (answer, why))
    print(json.dumps(now))
    return 0


if __name__ == "__main__":
    sys.exit(main())

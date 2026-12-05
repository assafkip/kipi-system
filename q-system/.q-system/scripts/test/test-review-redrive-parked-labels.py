#!/usr/bin/env python3
"""review-redrive must honour the three park labels (ASK-872).

THE DEFECT, measured 2026-08-16 and still true on main 2026-12-05
------------------------------------------------------------------
`linear-worker.sh` refuses to pick an issue carrying `owner:assaf`,
`needs-scope` or `blocked:capability`, in BOTH of its selectors (:1086, :1098,
:1102 and :1125-1126), with a comment saying why: those three labels are the
system's only park mechanism.

`review-redrive.py` dispatches the same agents at the same issues and read none
of them:

    $ grep -n 'owner:assaf|needs-scope|blocked:capability' review-redrive.py
    (no hits)

It selects on PR CI/verdict state only. So all three labels stopped the
fresh-pick path and none stopped the redrive. `blocked:capability` is the
sharpest: the redrive kept handing the issue to an agent that provably could not
finish it, at a full agent run plus a review per pass.

WHY THERE IS A FIXTURE LINEAR SERVER AND NOT A STUBBED FUNCTION
---------------------------------------------------------------
The park lookup is the part that can be wrong: one batched aliased GraphQL call,
an alias that answers about a different issue, an id Linear does not resolve.
Monkeypatching `park_labels` would test the filter and skip all of that. So this
serves real HTTP on localhost through `KIPI_LINEAR_API_URL`, and the module runs
its real query builder and its real response reader against it. Nothing here
reaches live Linear: the key is fake and the URL points at this process.

THE NEGATIVE CASE IS NOT OPTIONAL
---------------------------------
The dangerous failure of this change is OVER-skipping -- a PR parked that should
have re-entered, which is the 29-hour park review-redrive.py exists to end. So
every positive case is paired with the same fixture carrying no labels, and the
unreachable-Linear case asserts the redrive still runs.

Run: python3 test-review-redrive-parked-labels.py   (exit 0 = pass, 1 = fail)
"""
import importlib.util
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent

failures = []


def check(name, got, want):
    if got != want:
        failures.append("%s: got %r, want %r" % (name, got, want))


# --- a fixture Linear ---------------------------------------------------------
# LABELS maps an issue identifier to the labels Linear reports for it. A value of
# None means "Linear resolved nothing for that id", which is a clean 200 that
# still answers nothing -- a real shape, not an invented one.
LABELS = {}
CALLS = []          # one entry per HTTP request, so "one batched call" is testable
SERVER_DOWN = [False]


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):           # keep the test output clean
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        CALLS.append(body)
        if SERVER_DOWN[0]:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b'{"errors":[{"message":"fixture is down"}]}')
            return
        data = {}
        # Answer under the alias the query asked with, exactly as Linear does.
        for alias, ident in sorted(body.get("variables", {}).items()):
            alias = alias.replace("v", "i", 1)
            labels = LABELS.get(ident)
            if labels is None:
                data[alias] = None
                continue
            data[alias] = {
                "identifier": ident,
                "labels": {"nodes": [{"name": n} for n in labels]},
            }
        payload = json.dumps({"data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


srv = HTTPServer(("127.0.0.1", 0), _Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["KIPI_LINEAR_API_URL"] = "http://127.0.0.1:%d/graphql" % srv.server_port
os.environ["KIPI_LINEAR_API_KEY"] = "fixture-key-not-a-real-one"

# Imported AFTER the env is set: linear-sync.py reads KIPI_LINEAR_API_URL into a
# module-level constant at import time.
spec = importlib.util.spec_from_file_location("rr", SCRIPTS / "review-redrive.py")
rr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rr)


# --- the fixture PR -----------------------------------------------------------
# The shape that redrives today: red on a reviewer slot, attributable to an agent
# plus an issue through the branch tail, not a draft, same-repo head.
FAILING_ROLLUP = [
    {"__typename": "CheckRun", "name": "validate",
     "status": "COMPLETED", "conclusion": "SUCCESS"},
    {"__typename": "StatusContext", "context": "kipi/reviewer-approved",
     "state": "FAILURE"},
]


def pr(number, issue):
    return {
        "number": number,
        "isDraft": False,
        "isCrossRepository": False,
        "headRefName": "sana/%s" % issue.lower(),
        "title": "a change the reviewer refused (%s)" % issue,
        "headRefOid": "b61f215a52007610ce66bf39c9b45ce0a837f838",
        "url": "https://github.com/assafkip/kipi-system/pull/%s" % number,
        "statusCheckRollup": FAILING_ROLLUP,
    }


def offered(pr_objs, record=None):
    """candidates() over a fixture PR list, with stderr captured.

    A FAILING reviewer slot with no verdict record is the ASK-318 refusal, not
    this path, so the record is written: a REQUEST CHANGES review that IS usable
    is what makes the PR a live rework candidate.
    """
    rr.CI.list_prs = lambda repo_dir: pr_objs
    import io
    import contextlib
    with tempfile.TemporaryDirectory() as records:
        for obj in pr_objs:
            path = Path(rr.record_path(records, obj["number"], "assafkip/kipi-system"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(record or {
                "verdict": "REQUEST CHANGES",
                "usable": True,
                "head_sha": obj["headRefOid"],
            }))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = rr.candidates("/nonexistent-repo", records)
    return got, err.getvalue()


rr.slug_for_repo = lambda repo_dir: "assafkip/kipi-system"


def reset(labels):
    LABELS.clear()
    LABELS.update(labels)
    CALLS[:] = []
    SERVER_DOWN[0] = False


# =============================================================================
# 0. SETUP PROOF. Without this the three skips below could all pass because the
#    fixture never redrove anything in the first place.
# =============================================================================
reset({"ASK-900": []})
got, err = offered([pr(90, "ASK-900")])
check("SETUP: an unparked red PR is offered", len(got), 1)
if got:
    check("SETUP: offered as rework, the live action", got[0]["action"], "rework")

# =============================================================================
# 1. THE REPRODUCER, one case per park label. Each must skip, and the log must
#    name the label -- an unexplained disappearance from the queue is the same
#    silence this script exists to end.
# =============================================================================
for label in ("owner:assaf", "needs-scope", "blocked:capability"):
    reset({"ASK-900": [label]})
    got, err = offered([pr(90, "ASK-900")])
    check("REPRODUCER %s: the parked PR is not offered" % label, len(got), 0)
    check("REPRODUCER %s: the log names the label" % label, label in err, True)
    check("REPRODUCER %s: the log names the PR" % label, "90" in err, True)

# =============================================================================
# 2. THE NEGATIVE CASE. Same fixture, labels Linear really returns on a live
#    issue, none of them a park. Over-skipping is the dangerous failure here.
# =============================================================================
reset({"ASK-900": ["owner:sana", "bug", "parked-elsewhere"]})
got, err = offered([pr(90, "ASK-900")])
check("NEGATIVE: a non-park label does not park the PR", len(got), 1)

# A label that merely CONTAINS a park string is not that label.
reset({"ASK-900": ["needs-scoped-review"]})
got, err = offered([pr(90, "ASK-900")])
check("NEGATIVE: a label that only contains a park string is not a park",
      len(got), 1)

# =============================================================================
# 3. ONE BATCHED CALL, never one per PR. The DoR forbids a second per-PR call,
#    and at 50 open PRs a per-PR lookup is 50 round trips per redrive cycle.
# =============================================================================
reset({"ASK-900": [], "ASK-901": ["needs-scope"], "ASK-902": []})
got, err = offered([pr(90, "ASK-900"), pr(91, "ASK-901"), pr(92, "ASK-902")])
check("BATCH: the two unparked PRs are offered and the parked one is not",
      sorted(c["pr"] for c in got), [90, 92])
check("BATCH: exactly one HTTP call for three PRs", len(CALLS), 1)

# =============================================================================
# 4. NO CANDIDATES, NO CALL. A quiet board must not spend a Linear round trip.
# =============================================================================
reset({})
got, err = offered([])
check("QUIET: nothing offered", len(got), 0)
check("QUIET: and Linear was never asked", len(CALLS), 0)

# =============================================================================
# 5. LINEAR UNREACHABLE. Fail OPEN and say so. The blast radius of this change
#    is over-skipping; a Linear outage must not silently switch the redrive off
#    fleet-wide, and an instance with no Linear key must behave as it does today.
# =============================================================================
reset({"ASK-900": []})
SERVER_DOWN[0] = True
got, err = offered([pr(90, "ASK-900")])
check("OUTAGE: the redrive still runs", len(got), 1)
check("OUTAGE: and it says the park state could not be read",
      "park" in err.lower(), True)

# =============================================================================
# 6. AN ID LINEAR DOES NOT RESOLVE. A clean 200 that answers nothing about the
#    issue. Same direction as the outage: offered, and named in the log.
# =============================================================================
reset({"ASK-900": None})
got, err = offered([pr(90, "ASK-900")])
check("UNRESOLVED: the PR is still offered", len(got), 1)
check("UNRESOLVED: and the log names the issue", "ASK-900" in err, True)

# =============================================================================
# 7. THE ALIAS MUST ANSWER ABOUT THE ISSUE IT WAS ASKED UNDER. A response keyed
#    by position rather than by alias would read PR #91's park onto PR #90.
# =============================================================================
reset({"ASK-900": ["blocked:capability"], "ASK-901": []})
got, err = offered([pr(90, "ASK-900"), pr(91, "ASK-901")])
check("ALIAS: the park lands on the issue that carries it",
      [c["pr"] for c in got], [91])

srv.shutdown()

if failures:
    print("FAIL (%d)" % len(failures))
    for f in failures:
        print("  - %s" % f)
    sys.exit(1)
print("PASS: review-redrive honours owner:assaf, needs-scope and "
      "blocked:capability, in one batched call, and fails open when it cannot ask")
sys.exit(0)

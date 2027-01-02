#!/usr/bin/env python3
"""wait-has-consumer.py: name what will do the work a hold waits on (ASK-4306).

Rule-ID: RULE-2026-11-09-B
Founder, 2026-11-09: "No agent can be waiting on things that are never gonna get
done... It should be fixed in code."

  wait-has-consumer.py ASK-4195              # a ticket
  wait-has-consumer.py assafkip/kipi-system#701   # or  kipi-system#701 : a PR

Prints the named consumer and exits 0, or prints "nothing picks this up: <why>"
and exits 1. Exit 2 means the check could not look (Linear or GitHub did not
answer): that is neither a consumer nor proof of none, so a caller refuses on it.
Exit 64 is a bad argument. lane-mark.py hold calls consumer_for() in-process;
wait-guard.sh wraps the CLI for shell watchers (`--waiter ASK-n` names the waiting lane).

SCAR. 2026-11-09: ASK-3834's lane held V8 on ASK-4195 and V6 on ASK-4277. Both are
spillover tickets filed through the fleet-alert path, which linear-worker.sh
is_fleet_alert() skips, so no worker would ever pick them; the nightly triage
promotes 60 a night against 1,094 queued. The lane waited on work nothing would do.
test_no_handoff_to_nobody.py checks a message's wording and never a real wait.

FOUR CONSUMERS (a scheduled queue counts only while the ticket is within its whole-window cap, so it acts inside 24h), EACH READ FROM THE CODE THAT ACTS, NEVER A COPY OF ITS RULE.
  * An open PR with an owner: pr-owner.py is imported, and its own repo set
    (fleet_repos), kill switch, archive guard and head-provenance test are asked.
    A PR in a repo pr-owner does not sweep, or a fork PR, has no owner.
  * A ticket the worker would pick: ready() is CUT OUT OF linear-worker.sh by AST
    (worker_rule) and run on the ticket, the way tests/test_hold_label_consumers.py
    cuts the same function for its census. A retyped ready() agrees on the day it
    is written and then drifts; this one cannot, and it fails loudly (CannotLook)
    if the worker's text changes shape instead of falling back to a private rule.
  * A ticket In Progress with a live lane-mark.py marker or a live worker claim:
    linear-sync.py lane_marker() and live_claim(), the same two the worker reads.
  * A scheduled queue: linear-dor-drafter.py (no-DoR, needs-scope) and linear-alert-triage.py
    (alert tickets), only while the job's own stable batches can reach the ticket
    inside 24h: the per-run --limit times the runs its plist implies, minus the
    slots plan-shaped tickets consume in every run without ever being written.
    Beyond that: "queued behind N", a wait on nobody.
A started ticket with neither is judged by ready() too, because started_open
releases a ticket abandoned past the lane window back to the worker.
"""
import ast
import importlib.util
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
TICKET_RX = re.compile(r"^[A-Z][A-Z0-9]*-\d+$")
PR_RX = re.compile(r"^(?:(?P<owner>[\w.-]+)/)?(?P<repo>[\w.-]+)#(?P<n>\d+)$")

NO_ONE = "nothing picks this up: "

ISSUE_Q = """query($id: String!) { issue(id: $id) {
  id identifier title description state { name type } startedAt project { name }
  labels { nodes { name } } } }"""

# What ready() needs from the worker's heredoc besides itself. Named, so a rename
# in the worker fails the cut rather than leaving ready() with a missing global.
_WORKER_FUNCS = ("project_of", "route_of", "is_fleet_alert", "in_this_repo", "started_hold", "started_open", "ready")
_WORKER_ASSIGNS = ("ALERT_MARKER", "QUEUE_STATES", "STARTED_WHY", "_started_memo")


class CannotLook(Exception):
    """A source did not answer. Not the same claim as "there is no consumer"."""


_MODS = {}


def _load(key, filename, modname):
    if key not in _MODS:
        spec = importlib.util.spec_from_file_location(modname, SCRIPTS / filename)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[modname] = mod
        spec.loader.exec_module(mod)
        _MODS[key] = mod
    return _MODS[key]


def linear_sync():
    return _load("ls", "linear-sync.py", "linear_sync_for_wait")


def pr_owner():
    return _load("po", "pr-owner.py", "pr_owner_for_wait")


def state_dir() -> str:
    return os.environ.get("KIPI_STATE_DIR") or os.path.expanduser("~/.config/kipi")


def local_projects() -> set:
    """Board projects the DISPATCHER enters: where a worker can actually run.

    SCAR (PR #712 review, round 1): the first cut returned every registry row with a
    checkout, 14 projects, while the dispatcher's own set (fleet_candidates() in
    kipi-dispatch.sh, which requires dispatch.enabled) held 3. A hold on a ticket in
    Alice read "the worker would pick it" and nothing ever entered that checkout.
    So the set is pr-owner.py's fleet_repos(), which cuts fleet_candidates out of
    the dispatcher and runs it, minus any checkout with a .kipi-no-dispatch kill
    switch (repo-preflight.sh), joined to the board project by checkout path.
    """
    po = pr_owner()
    try:
        rows, targets = po.fleet_repos(po.ROOT)
    except SystemExit as exc:
        raise CannotLook(str(exc.code)[:160])
    lr = _load("lr", "linear_registry.py", "linear_registry_for_wait")
    _OVERLAY["path"] = os.environ.get("KIPI_DISPATCH_TARGETS") or targets or None
    facts = lr.registry_facts(lr.default_registry_path(), None, _OVERLAY["path"])
    if not facts.get("ok"):
        raise CannotLook("instance-registry.json could not be read, so which projects a worker covers is unknown")
    by_path = {os.path.realpath(r["path"]): r["project"] for r in facts.get("local_repos") or [] if r.get("project")}
    out = set()
    for _name, path, _remote in rows:
        if po.pause_file(path, po.slug_for(po.ROOT, path, targets)):
            continue
        proj = by_path.get(os.path.realpath(path))
        # The home row is the checkout running this (a worktree has a different
        # path from the registry row), and the registry names its project.
        if not proj and os.path.realpath(path) == os.path.realpath(po.ROOT):
            proj = facts.get("skeleton_project")
        if proj:
            out.add(proj)
    return out


def worker_rule(worker_text=None):
    """The ast.Module holding linear-worker.sh's ready() and what it needs, cut out by AST.

    Raises CannotLook when the worker's text no longer has the shape this cut
    needs. There is no fallback rule: a private copy is what this exists to avoid.
    """
    if worker_text is None:
        worker_text = (SCRIPTS / "linear-worker.sh").read_text()
    blocks = [b for b in re.findall(r"<<'PY'\n(.*?)\nPY\n", worker_text, flags=re.S) if "\ndef ready(" in b]
    if len(blocks) != 1:
        raise CannotLook(f"linear-worker.sh: expected one heredoc defining ready(), found {len(blocks)}")
    tree = ast.parse(blocks[0])
    keep, seen = [], set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in _WORKER_FUNCS:
            keep.append(node)
            seen.add(node.name)
        elif (isinstance(node, ast.Assign) and len(node.targets) == 1
              and isinstance(node.targets[0], ast.Name) and node.targets[0].id in _WORKER_ASSIGNS):
            keep.append(node)
            seen.add(node.targets[0].id)
    missing = (set(_WORKER_FUNCS) | set(_WORKER_ASSIGNS)) - seen
    if missing:
        raise CannotLook(f"linear-worker.sh no longer defines {sorted(missing)}, so its ready() cannot be cut out")
    module = ast.Module(body=keep, type_ignores=[])
    return module


# The dispatch overlay local_projects() resolved, so _routes() reads the SAME rows.
# Without it a Repo: line naming an overlay-only client repo routed to a
# pseudo-project here while that repo worker picks it (PR #1161 review round 2).
_OVERLAY = {"path": None}


def _routes() -> tuple:
    """(linear_registry, alias map) for route_of (ASK-5296). An unreadable registry
    gives no aliases, which routes only by the raw Repo: name."""
    lr = _load("lr", "linear_registry.py", "linear_registry_for_wait")
    overlay = os.environ.get("KIPI_DISPATCH_TARGETS") or _OVERLAY["path"]
    return lr, lr.registry_facts(lr.default_registry_path(), None, overlay).get("repo_routes") or {}


def _worker_ready(issue: dict, project: str) -> tuple:
    """(ready, ns): linear-worker.sh's own ready() run on this ticket."""
    ls = linear_sync()
    lr, routes = _routes()
    ns = {"ls": ls, "now": datetime.now(timezone.utc), "state_dir": state_dir(), "repo_project": project,
          "lr": lr, "REPO_ROUTES": routes}
    exec(compile(worker_rule(), "linear-worker.sh:ready", "exec"), ns)
    try:
        return bool(ns["ready"](issue)), ns
    except Exception as exc:
        raise CannotLook(f"the worker's ready() could not run on {issue.get('identifier')} ({str(exc)[:120]})")


def _ticket(ident: str):
    ls = linear_sync()
    try:
        node = (ls.graphql(ISSUE_Q, {"id": ident}) or {}).get("issue")
    except ls.LinearAPIError as exc:
        if ls._ENTITY_NOT_FOUND_RE.search(str(exc)):
            return None
        raise CannotLook(f"Linear did not answer for {ident} ({str(exc)[:100]})")
    except Exception as exc:
        raise CannotLook(f"Linear did not answer for {ident} ({str(exc)[:100]})")
    return node


WITHIN_HOURS = 24  # a consumer counts only if it acts inside this window (RULE-2026-11-09-B)


def _plist_text(name: str) -> str:
    try:
        return (SCRIPTS / name).read_text()
    except OSError as exc:
        raise CannotLook(f"{name} could not be read ({exc})")


def _plist_limit(name: str) -> int:
    """The per-run --limit, READ from the job's plist so this check cannot drift from the job."""
    text = _plist_text(name)
    # Inside a <string> element only, so a comment or a description that mentions
    # --limit cannot be read as the job's cap (PR #715 review, round 1 nit).
    m = re.search(r"<string>[^<]*--limit\s+(\d+)[^<]*</string>", text)
    if not m:
        raise CannotLook(f"{name} no longer passes --limit, so the per-run cap is unknown")
    return int(m.group(1))


def _plist_runs(name: str) -> int:
    """Runs inside WITHIN_HOURS, from the job's own StartInterval."""
    m = re.search(r"<key>StartInterval</key>\s*<integer>(\d+)</integer>", _plist_text(name))
    if not m or int(m.group(1)) <= 0:
        raise CannotLook(f"{name} has no usable StartInterval, so its cadence is unknown")
    return max(1, (WITHIN_HOURS * 3600) // int(m.group(1)))


def _plist_capacity(name: str) -> int:
    """The whole window's capacity: the per-run --limit times the runs in WITHIN_HOURS."""
    return _plist_limit(name) * _plist_runs(name)


def _dor_queue() -> list:
    """[(mode, identifier, persistent)] in the order linear-dor-drafter.py would
    take them in its next pass (its own fetch_draftable + prioritise, the same two
    calls its main() makes). The mode is kept because a "terminal" pass uses a cap
    slot and writes no Definition of Ready (PR #715 review, round 1 major).

    persistent marks a ticket the drafter SELECTS and then refuses: a plan-shaped
    title. main() calls exec_shape_reason before any write for draft/redraft, so
    such a ticket consumes a slot in every run and never leaves the queue. A
    terminal entry is not persistent: its one write removes it from the next
    fetch (ASK-7914 review, round 3).
    """
    dd = _load("dd", "linear-dor-drafter.py", "linear_dor_drafter_for_wait")
    ls = linear_sync()
    try:
        tid = ls.graphql('query{teams(filter:{key:{eq:"%s"}}){nodes{id}}}' % dd.TEAM_KEY, {})["teams"]["nodes"][0]["id"]
        rows = []
        for mode, i in dd.prioritise(dd.fetch_draftable(ls, tid)):
            persistent = mode in ("draft", "redraft") and bool(
                dd.exec_shape_reason(i.get("title") or "", ""))
            rows.append((mode, i["identifier"], persistent))
        return rows
    except Exception as exc:
        raise CannotLook(f"the DoR drafter's queue could not be read ({str(exc)[:100]})")


def _triage_queue() -> list:
    """Identifiers in the order linear-alert-triage.py takes them: its own lane_pools()
    eligible list, oldest first. Held and refused alerts are not in it."""
    at = _load("at", "linear-alert-triage.py", "linear_alert_triage_for_wait")
    try:
        eligible, _refused, _held = at.lane_pools(linear_sync())
        return [i["identifier"] for i in eligible]
    except Exception as exc:
        raise CannotLook(f"the alert triage queue could not be read ({str(exc)[:100]})")


def _queue_row(raw) -> tuple:
    """(mode, identifier, persistent) from one queue row.

    The triage queue carries bare identifiers. A two-tuple DoR row is a fixture
    with no title to judge, so it is not known to be refused and drains like
    ordinary work; the real _dor_queue returns the third element.
    """
    if not isinstance(raw, tuple):
        return None, raw, False
    return raw[0], raw[1], bool(raw[2]) if len(raw) > 2 else False


def _selected_within(rows: list, ident: str, limit: int, runs: int) -> bool:
    """Does a stable queue reach ident inside `runs` batches of `limit`?

    Each run takes the first `limit` rows. A selected ordinary row is written and
    leaves the queue; a persistent row is selected and refused, so it stays and
    consumes a slot in every later run. If a whole run removes nothing, the queue
    is stuck and more runs cannot reach the target.
    """
    pending = list(rows)
    for _ in range(max(0, runs)):
        batch = pending[:limit]
        if any(row[1] == ident for row in batch):
            return True
        kept, removed = [], False
        for n, row in enumerate(pending):
            if n < limit and not row[2]:
                removed = True
                continue
            kept.append(row)
        if not removed:
            return False
        pending = kept
    return False


def _queue_consumer(ident: str, issue: dict, labels: set, projects: set) -> tuple:
    """(consumer_text | None, note). A scheduled job counts only while the ticket sits
    within its whole-window capacity, so it acts inside WITHIN_HOURS. Beyond the cap
    the note says how far behind it is: that is a wait on nobody.
    """
    if "owner:sana" not in labels or labels & {"owner:assaf", "blocked:capability"}:
        return None, ""
    proj = (issue.get("project") or {}).get("name") or ""
    if proj not in projects:
        return None, ""
    desc = issue.get("description") or ""
    if "kipi-alert-fingerprint" in desc:
        queue, job, plist, what = _triage_queue, "linear-alert-triage.py (com.kipi.linear-alert-triage)", \
            "com.kipi.linear-alert-triage.plist", "promote-or-hold"
    elif "needs-scope" in labels or "Definition of Ready" not in desc:
        queue, job, plist, what = _dor_queue, "linear-dor-drafter.py (com.kipi.linear-dor)", \
            "com.kipi.linear-dor.plist", "write its Definition of Ready"
    else:
        return None, ""
    rows = [_queue_row(x) for x in queue()]
    order = [r[1] for r in rows]
    if ident not in order:
        return None, ""
    behind = order.index(ident)
    cap = _plist_capacity(plist)
    limit = _plist_limit(plist)
    runs = _plist_runs(plist)
    mode, _, persistent = rows[behind]
    if queue is _dor_queue and mode not in ("draft", "redraft"):
        return None, f"; {job.split()[0]} would only mark {ident} {mode or 'unknown'}, which writes no Definition of Ready"
    if persistent:
        return None, f"; {job.split()[0]} refuses {ident} as plan-shaped and writes no Definition of Ready"
    stuck = sum(1 for r in rows[:behind] if r[2])
    if _selected_within(rows, ident, limit, runs):
        note = f", {stuck} earlier plan-shaped ticket(s) stay queued after every run" if stuck else ""
        return (f"{job} will {what} for {ident} inside {WITHIN_HOURS}h "
                f"(position {behind + 1} of {len(order)}, cap {cap} per {WITHIN_HOURS}h{note})"), ""
    if stuck:
        return None, (f"; {ident} is queued behind {stuck} plan-shaped ticket(s) in {job.split()[0]} "
                      f"that stay queued after every run, so no run selects it inside {WITHIN_HOURS}h")
    return None, f"; queued behind {behind} in {job.split()[0]}, which takes {cap} per {WITHIN_HOURS}h, so not inside {WITHIN_HOURS}h"


def _why_not(issue: dict, ns: dict, projects: set, note: str = "") -> str:
    labels = {l["name"] for l in issue["labels"]["nodes"]}
    proj = (issue.get("project") or {}).get("name")
    if "owner:assaf" in labels:
        return "it carries owner:assaf, which the worker never takes"
    if "owner:sana" not in labels:
        return "it has no owner:sana label"
    if "needs-scope" in labels:
        return "it carries needs-scope, which the worker refuses as unexecutable" + note
    if "blocked:capability" in labels:
        return "it carries blocked:capability, which the worker refuses"
    if ns["is_fleet_alert"](issue):
        return "it is a fleet alert ticket (kipi-alert-fingerprint), which linear-worker.sh is_fleet_alert() skips" + note
    if not proj or proj not in projects:
        return f"its project {proj or '(none)'!r} has no checkout a worker runs in"
    desc = issue.get("description") or ""
    if "Definition of Ready" not in desc:
        return "it has no Definition of Ready, so the worker does not pick it" + note
    state = issue["state"]
    if state["type"] == "started":
        held = ns["started_hold"](issue)
        return (f"it is {state['name']} with no live lane marker and no worker claim "
                f"({held or 'the worker declined it'})")
    return f"linear-worker.sh ready() refuses it in state {state['name']}"


def _consumer_for_ticket(ident: str, waiter: str = "") -> tuple:
    ls = linear_sync()
    if waiter and waiter == ident:
        return False, NO_ONE + f"{ident} is the lane's own ticket; a lane cannot be the consumer of its own wait"
    issue = _ticket(ident)
    if not issue:
        return False, NO_ONE + f"{ident} does not exist on the board"
    state = issue["state"]
    if state["type"] in ("completed", "canceled"):
        return False, NO_ONE + f"{ident} is {state['name']}, so there is no work left for a hold to wait on"
    if state["type"] == "started":
        marker = ls.lane_marker(ident)
        if marker.startswith("its lane marker"):
            # lane_marker() reads an unreadable marker as live so the fleet stays
            # off the ticket (fail closed). For THIS question the direction inverts:
            # a marker nobody can read is not proof anyone is working.
            raise CannotLook(marker)
        if marker:
            return True, f"{ident} is {state['name']} with a live lane marker ({marker})"
        claim = ls.live_claim(os.path.join(state_dir(), "worktrees"), ident)
        if claim:
            return True, f"{ident} is {state['name']} with {claim}"
    projects = local_projects()
    # The ROUTED project, not the board one (ASK-5296, PR #1161 review minor 2):
    # a ticket whose DoR Repo: line names another repo is picked by THAT worker,
    # and asking only the board project's worker reported "nothing picks this up".
    lr, routes = _routes()
    proj = lr.route_project(issue.get("description"), (issue.get("project") or {}).get("name"), routes) or ""
    ready, ns = _worker_ready(issue, proj if proj in projects else "\0no-checkout")
    if ready:
        return True, f"linear-worker.sh would pick {ident} (owner:sana, a Definition of Ready, project {proj})"
    labels = {l["name"] for l in issue["labels"]["nodes"]}
    found, note = _queue_consumer(ident, issue, labels, projects)
    if found:
        return True, found
    return False, NO_ONE + f"{ident}: " + _why_not(issue, ns, projects, note)


def _lane_pr(waiter: str) -> str:
    """The `pr` the waiting lane's own marker says it drives ('' when none or unreadable)."""
    d = os.environ.get("KIPI_LANES_DIR") or os.path.expanduser("~/.config/kipi/lanes")
    try:
        return str(json.load(open(os.path.join(d, waiter + ".json"))).get("pr") or "")
    except (OSError, ValueError, AttributeError):
        return ""


# pr-owner.decide() actions that are an act within WITHIN_HOURS. Everything else
# (skip, reopened, young, wait, outside, outside-filed, hold) is pr-owner declining.
# "ladder" stays in: cap-ladder.py is a real consumer of that PR.
PR_OWNER_ACTS = frozenset({"ladder", "take-in", "seal", "restack", "merge", "update", "review", "close-superseded",
                           "close-requeue", "close-comment"})


def _lane_for_pr(po, pr: dict) -> str:
    """Name the live lane or worker claim that drives this PR's ticket, or ''."""
    ls = linear_sync()
    for ident in po.ticket_candidates(pr["branch"], pr["title"]):
        marker = ls.lane_marker(ident)
        if marker.startswith("its lane marker"):
            raise CannotLook(marker)
        if marker:
            return f"{ident}'s {marker}"
        claim = ls.live_claim(os.path.join(state_dir(), "worktrees"), ident)
        if claim:
            return f"{ident} with {claim}"
    return ""


def _consumer_for_pr(m, waiter: str = "") -> tuple:
    mine = _lane_pr(waiter) if waiter else ""
    if mine and mine != "-":
        mm = PR_RX.match(mine) or re.match(r"^(?P<n>\d+)$", mine)
        # A bare number carries no repo, so it is read against any repo: refusing a
        # wait on a different repo's same-numbered PR is the safe side (pr-owner.py
        # defers to a live lane on the PR it drives).
        if mm and mm.group("n") == m["n"] and (not mm.groupdict().get("repo") or mm.group("repo") == m["repo"]):
            return False, NO_ONE + f"{m['repo']}#{m['n']} is the PR the lane itself drives; pr-owner.py defers to a live lane, so it cannot be the consumer of that lane's wait"
    po = pr_owner()
    ci = po.ci_redrive()
    repo, number, owner = m["repo"], int(m["n"]), m["owner"]
    try:
        rows, targets = po.fleet_repos(po.ROOT)
    except SystemExit as exc:
        raise CannotLook(str(exc.code)[:160])
    for name, path, _remote in rows:
        slug = po.slug_for(po.ROOT, path, targets)
        if not slug or slug.split("/")[-1] != repo or (owner and slug.split("/")[0] != owner):
            continue
        try:
            if po.archived(path, name) or po.archived(path, slug):
                return False, NO_ONE + f"{slug} is behind the archive guard, which pr-owner.py does not read (RULE-2026-10-23-B)"
        except RuntimeError as exc:
            raise CannotLook(str(exc)[:160])
        if stop := po.pause_file(path, slug):   # pr-owner.py's own question (PR 1886 round 1)
            return False, NO_ONE + f"{slug} is paused by the kill switch {stop}, so pr-owner.py skips it"
        try:
            raw = po.gh_json(["pr", "view", str(number), "-R", slug, "--json", po.PR_FIELDS + ",state,commits,files"])
        except (RuntimeError, ValueError) as exc:
            raise CannotLook(f"gh could not read {slug}#{number} ({str(exc)[:100]})")
        if not raw or str(raw.get("state")).upper() != "OPEN":
            return False, NO_ONE + f"{slug}#{number} is not open"
        if ci.head_provenance(raw) != ci.SAME_REPO:
            return False, NO_ONE + f"{slug}#{number} has a head outside the repo (a fork or unstated), and pr-owner.py acts on none of those"
        # A CONSUMER COUNTS ONLY WHEN ITS OWN DECISION CODE SAYS IT ACTS (PR #715 round 2,
        # major). "The PR is open" named pr-owner.py for a PR it leaves alone for 48h (young)
        # or indefinitely (reopened), so the check said wait while nothing moved. Ask decide().
        pr = po.normalize(slug, name, path, raw)
        now = po.now_s()
        state = po.load_state(Path(os.environ.get("KIPI_PR_OWNER_STATE") or po.live_state()))
        # The ladder is live ownership even inside the age gate; the other detail reads keep their old gate.
        try:
            pr["ladder"] = po.ladder_check(pr)
            if now - (pr["created"] or now) >= po.AGE_S or ((state.get("orders") or {}).get(f"{slug}#{number}") or {}).get("order"):
                st = po.gh_json(["api", f"repos/{slug}/commits/{pr['head']}/status"])
                pr["reviewer"] = po.reviewer_state((st or {}).get("statuses"), po.floor_desc())
                if pr["touches_ledger"]:
                    pr["lessons"] = po.lessons_verdict(slug, pr)
                if pr["ci"] == "none":
                    pr["no_ci"] = po.no_workflows(slug, pr["base"])
        except (OSError, RuntimeError, ValueError) as exc:
            raise CannotLook(f"could not read {slug}#{number} for pr-owner.py's decide() ({str(exc)[:100]})")
        d = po.decide(pr, now, state, po.read_ticket, 1)
        if d["action"] == "hold":
            raise CannotLook(f"pr-owner.py could not read live ownership for {slug}#{number}: {d['reason']}")
        if d.get("owner") in ("reviewer", "lane", "worker", "cap-ladder"):
            return True, f"{d['owner']} owns open PR {slug}#{number} (pr-owner.py decide(): {d['action']}; {d['reason']})"
        if d["action"] in PR_OWNER_ACTS:
            return True, f"pr-owner.py (hourly, com.kipi.pr-owner) owns open PR {slug}#{number} (its decide(): {d['action']})"
        if d.get("mover"):
            return True, f"{d['mover']} takes open PR {slug}#{number}, as linear-worker.sh --next-actor says ({d['reason']})"
        lane = _lane_for_pr(po, pr)
        if lane:
            return True, f"{lane} drives open PR {slug}#{number}; pr-owner.py would not act ({d['action']}: {d['reason']})"
        return False, NO_ONE + f"{slug}#{number}: pr-owner.py's own decide() says {d['action']} ({d['reason']}), and no live lane marker or worker claim names a ticket on its branch"
    return False, NO_ONE + f"{repo} is not in the fleet set pr-owner.py sweeps, so nothing reviews, fixes or merges {repo}#{number}"


def consumer_for(ref: str, waiter: str = "") -> tuple:
    """(True, consumer) or (False, "nothing picks this up: why"). Raises CannotLook.

    `waiter` is the lane's own ticket: its own marker is never the consumer of its wait.
    """
    ref = (ref or "").strip()
    if TICKET_RX.match(ref):
        return _consumer_for_ticket(ref, waiter)
    m = PR_RX.match(ref)
    if m:
        return _consumer_for_pr(m, waiter)
    raise ValueError(f"{ref!r} is neither a ticket id like ASK-123 nor a PR like owner/repo#12")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    waiter = ""
    if len(argv) == 3 and argv[1] == "--waiter":
        waiter = argv[2]
        argv = argv[:1]
    if len(argv) != 1 or argv[0] in ("-h", "--help"):
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        return 64
    try:
        ok, text = consumer_for(argv[0], waiter)
    except ValueError as exc:
        print(f"wait-has-consumer: {exc}", file=sys.stderr)
        return 64
    except CannotLook as exc:
        print(f"wait-has-consumer: could not check: {exc}", file=sys.stderr)
        return 2
    print(text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""unlanded-work.py -- work on shared files that reached a project's main, sent to kipi-system.

THE SCAR (ASK-7405). The fleet built tickets on files the sync owns inside project repos and
merged them there. Nothing carried them to kipi-system, so the next sync put the old file back:
19 files by 2026-12-23, one of them a security script. The review refuses such a PR now. This
is for what is merged all the same: before the refusal, past it, or in a repo without it.

For each project it reads the default branch on GitHub, takes the files the next sync would
destroy (skeleton_bytes.unlanded, the one rule the follower and the review use too), finds every
commit and ticket behind each one, and reopens those tickets in kipi-system. It copies no file:
the carry is a build with a review, because the edit may be wrong for the other projects.

NO ROW ENDS WITH NOBODY. Each one names the script that moves it next:
  reopen   linear-worker.sh builds the carry.
  waits    the ticket is open, or worktree-reaper.py (every 2 h) first removes the old worker tree.
  rca      sent once and closed without landing: cap-ladder.py (every 2 h) writes the root cause
           and puts it back in the queue. Never a second blind reopen.
           The same for every canceled ticket the ladder has not judged for these commits: somebody
           said no to the ticket, so only a judgement may start it again.
  decided  the ladder canceled it, and its RCA names every file. Only then may the sync replace them.
  unnamed  the ladder canceled it, but its RCA is gone or misses a file. The sync still holds that
           file, and linear-triage-health.py reports it red.
  declined a canceled ticket has a comment that names every commit of the row: somebody judged this
           very work and wrote it down (ASK-7604). Nothing is written, and the sync still holds the
           file: the project takes kipi-system's version back, and the row is gone.
  paused   the project's registry row says "paused"; removing that field starts it.

CARRIED is proven for each commit on each file, in one of three ways:
  git      a version kipi-system shipped since then already holds the change (in_a_version)
  named    a kipi-system commit on the file names the project's commit
  ticket   a corrected carry: the ticket was sent with this very commit in it, and after that a
           kipi-system commit on the file names the ticket (carried_by)
The same ticket and a later date are no proof. Two reviews of PR 1703 found work that such a guess
let the sync write over: a commit made while the ticket was open was never in its text, and the
carry of the first commit then counted for both.

  unlanded-work.py [--json] [--apply] [--no-fetch]   report; --apply writes to Linear
  unlanded-work.py --show COMMIT                     the commit, from whichever project has it
  unlanded-work.py --released REPO PATH...           for the sync: COMMIT<TAB>PATH of each file it
           may replace: every commit on it is carried or decided, or it is git's own merge of
           versions kipi-system shipped (two follower merges had made such files by 2026-12-24, and
           no ticket could ever have released them). One commit nobody judged holds the file.
           Exit 1, nothing printed: Linear gave no answer.

Exit 0, or 1 when a project could not be read or a write was refused.
"""
from __future__ import annotations

import argparse
import functools
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import skeleton_bytes  # noqa: E402

SKELETON_PROJECT = "kipi-system"
# A commit that names no ticket is told here, on the ticket of the whole class.
CLASS_TICKET = "ASK-7405"
# The voice engine has its own owner, and the sync refuses a project ahead on it by itself.
NOT_OURS = ("plugins/kipi-core/voiceloop/",)
TICKET = re.compile(r"\bASK-\d+\b")
# cap-ladder.py's own words when it cancels, then fable-escalate.py's file name for the RCA.
LADDER_CANCEL = "Canceled by cap-ladder.py"
LADDER_RCA = r"(/\S*/rca-cap-%s-\S+?\.md)"
OPEN = ("triage", "backlog", "unstarted", "started")
OWNER = "owner:sana"
SHORT = 7        # as many characters of a commit as a person writes
# linear-worker.sh's ready() never picks a ticket with one of these. Each of them spoke about
# getting the first build done, and a merged commit proves that build is done. The carry is a new
# task with its own Definition of Ready, so they come off with the reopening.
LIVE_CHECK = "needs-live-check"
SPENT_LABELS = ("step0:already-built", LIVE_CHECK, "needs-scope", "blocked:capability", "owner:assaf")

READ = """query($id:String!,$key:String!,$cancel:String!,$short:String!){issue(id:$id){id identifier description
 state{type} project{name} team{id} labels{nodes{id name}}
 relations{nodes{type relatedIssue{identifier}}}
 comments(filter:{body:{contains:$key}}){nodes{id}}
 notes:comments(filter:{body:{contains:$short}}){nodes{body}}
 cancels:comments(filter:{body:{contains:$cancel}}){nodes{body}}}}"""
PLACES = """query($t:String!,$p:String!,$l:String!){
 team(id:$t){projects(filter:{name:{eq:$p}}){nodes{id}}}
 issueLabels(filter:{name:{eq:$l}}){nodes{id}}}"""


STARTED = """query($t:String!){team(id:$t){states(filter:{type:{eq:"started"}}){nodes{id position}}}}"""


def ledger_path() -> str:
    """The attempts ledger the worker and the ladder read."""
    return os.path.join(os.environ.get("KIPI_STATE_DIR") or os.path.expanduser("~/.config/kipi"),
                        "linear-worker-attempts.json")


@functools.lru_cache(maxsize=None)
def _sibling(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def projects(registry: str) -> list:
    """(name, path, paused) of every registered repo but kipi-system, where the work belongs."""
    with open(registry, encoding="utf-8") as fh:
        rows = json.load(fh)["instances"]
    out = []
    for row in rows:
        path = os.path.expanduser(row.get("path") or "")
        if os.path.exists(os.path.join(path, ".git")) \
                and not os.path.exists(os.path.join(path, "kipi-update-shipped-blobs.py")):
            out.append((row.get("name") or os.path.basename(path), path, row.get("paused") is True))
    return out


def _bytes(repo: str, spec: str):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}     # a hook's GIT_DIR would win
    done = subprocess.run(["git", "-C", repo, "cat-file", "blob", spec], capture_output=True, timeout=60, env=env)
    return done.stdout if done.returncode == 0 else None


def in_a_version(skeleton: str, repo: str, path: str, commit: str, when: str) -> bool:
    """Git's own merge answers: this commit's change, put on a version kipi-system shipped, changes
    nothing there. The versions are the one in force when the work was made and every later one. An
    older one does not count: a project that takes a change back would match what came before it."""
    entries, ref = _sibling("checkout-follow").entries, skeleton_bytes.main_ref(skeleton)

    def mode_and_bytes(where, at):
        mode = (entries(where, at, [path]).get(path) or " ").split()
        return (mode[0], _bytes(where, mode[1])) if mode else ("", None)

    try:
        before = mode_and_bytes(repo, commit + "^")
    except RuntimeError:
        before = ("", None)         # the repo's first commit
    after = mode_and_bytes(repo, commit)
    if after[1] is None:
        return False                # a deletion: there is no text to look for
    log = ("log", "--format=%H")
    ships = skeleton_bytes.git(skeleton, *log, f"--max-age={when}", ref, "--", path).split() \
        + skeleton_bytes.git(skeleton, *log, "-1", f"--min-age={when}", ref, "--", path).split()
    with tempfile.TemporaryDirectory() as tmp:
        names = [os.path.join(tmp, n) for n in ("ship", "before", "after")]
        for name, data in zip(names[1:], (before[1] or b"", after[1])):
            with open(name, "wb") as fh:
                fh.write(data)
        for ship in dict.fromkeys(ships):
            mode, data = mode_and_bytes(skeleton, ship)
            if data is None or (before[0] != after[0] and mode != after[0]):
                continue
            with open(names[0], "wb") as fh:
                fh.write(data)
            done = subprocess.run(["git", "merge-file", "-p", *names], capture_output=True, timeout=60)
            if done.returncode == 0 and done.stdout == data:
                return True
    return False


def carried(skeleton: str, repo: str, path: str, commit: str, when: str) -> bool:
    """The two proofs that need no ticket."""
    return bool(skeleton_bytes.git(skeleton, "log", "-1", "--format=%H", f"--grep={commit}",
                                   skeleton_bytes.main_ref(skeleton), "--", path).strip()) \
        or in_a_version(skeleton, repo, path, commit, when)


def carried_by(skeleton: str, issue: dict, path: str, commit: str) -> bool:
    """The third: the builder had this commit in the ticket, and a commit with the ticket's name came
    after. Never the class ticket: many commits name it that carry nothing."""
    told = re.search(re.escape(key_of(commit)) + r"@(\d+)", issue.get("description") or "")
    name = issue.get("identifier") or ""
    return bool(told and name != CLASS_TICKET and skeleton_bytes.git(
        skeleton, "log", "-1", "--format=%H", f"--max-age={int(told[1]) + 1}", "-E", f"--grep={name}([^0-9]|$)",
        skeleton_bytes.main_ref(skeleton), "--", path).strip())


def work_on(repo: str, ref: str, path: str, skeleton: str) -> list:
    """(ticket, commit, time) of every commit on `path` not proven carried, oldest first.

    ALL of them since the last version kipi-system shipped there, never only the newest: on
    2026-12-24 four tickets stood behind a newer one on the same file, and its carry would have
    taken them off the list. The report and --released both ask this, so a file the sync holds
    always has a row here."""
    def log(*args):
        return [r.split("\0") for r in skeleton_bytes.git(
            repo, "log", "--format=%H%x00%ct%x00%P%x00%s", *args, "--", path).splitlines()]

    follow, ours = _sibling("checkout-follow"), skeleton_bytes.shipped(skeleton).get(path, ())

    def entry(commit):
        return follow.entries(repo, commit, [path]).get(path)

    stops = [row[0] for row in log(ref) if entry(row[0]) in ours]
    out = []
    for commit, when, parents, subject in reversed(log(ref, "--not", *stops)):
        sides = parents.split()
        # The follower's own question: does git, merging again, settle this file the same way? Then
        # the merge holds nothing of its own, and the work of its two sides is in this list.
        if len(sides) == 2 and follow.same_as_git(repo, *sides, {path: entry(commit)}):
            continue
        ticket = (TICKET.search(subject) or [""])[0]
        if not carried(skeleton, repo, path, commit[:12], when):
            out.append((ticket, commit[:12], int(when)))
    return out


def work_in(repo: str, skeleton: str, fetch: bool = True) -> list:
    """One row per ticket with unlanded work on the repo's default branch, or per commit without one."""
    if fetch:
        skeleton_bytes.git(repo, "fetch", "--quiet", "origin")
    ref = skeleton_bytes.git(repo, "symbolic-ref", "refs/remotes/origin/HEAD").strip()
    found: dict = {}
    for path in skeleton_bytes.unlanded(skeleton_bytes.blobs_at(repo, ref), skeleton):
        if path.startswith(NOT_OURS):
            continue
        for ticket, commit, when in work_on(repo, ref, path, skeleton):
            found.setdefault(ticket or commit, []).append((when, commit, path))
    return [row_of(next(iter(TICKET.findall(key)), ""), [w[1:] for w in sorted(work, key=lambda w: w[0])])
            for key, work in found.items()]


def row_of(ticket: str, work: list) -> dict:
    """`work` is (commit, path), oldest commit first; `commit` is the newest, for the one-line reports."""
    commits = list(dict.fromkeys(c for c, _ in work))
    return {"commit": commits[-1], "commits": commits, "ticket": ticket, "work": work,
            "files": sorted({f for _, f in work})}


def still_open(skeleton: str, issue: dict, row: dict) -> dict:
    """The row without what the ticket's own carry brought, or {} when nothing is left."""
    left = [w for w in row["work"] if not carried_by(skeleton, issue, w[1], w[0])]
    return dict(row, **row_of(row["ticket"], left)) if left else {}


def collect(registry: str, skeleton: str, fetch: bool = True) -> tuple:
    """(rows, unread). A repo that could not be read is named, never taken for a clean one."""
    rows, unread = [], []
    for name, path, paused in projects(registry):
        try:
            rows += [dict(r, repo=name, paused=paused) for r in work_in(path, skeleton, fetch)]
        except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
            unread.append({"repo": name, "why": str(exc)[:200]})
    return rows, unread


def key_of(commit: str) -> str:
    return f"unlanded-work:{commit}"


def sent(issue: dict, row: dict) -> bool:
    """Has this ticket already been sent with every one of these commits?"""
    return all(key_of(c) in (issue.get("description") or "") for c in row["commits"])


def carry_text(row: dict, live_check: bool = False) -> str:
    """What the builder reads. It names no project: kipi-system is public, and ticket text ends
    up in commits. The worker takes a ticket only with a Definition of Ready, and every ticket
    names its Consumer and Action (RULE-2026-12-13-CONSUMER)."""
    files = "".join(f"  * `{f}`\n" for f in row["files"])
    show = "".join(f"  * `python3 q-system/.q-system/scripts/unlanded-work.py --show {c}`\n" for c in row["commits"])
    # carried_by never takes the class ticket's name for a proof, so its work asks for the commits.
    names = "names this ticket" if row["ticket"] not in ("", CLASS_TICKET) \
        else "names " + ", ".join(f"`{c}`" for c in row["commits"])
    keys = "\n".join(f"<!-- {key_of(c)}@{int(time.time())} -->" for c in row["commits"])
    # The label comes off, or the worker would not take the ticket. The check it stood for stays.
    check = ("* **Also done only when:** the live check of the first build has its proof. It was still "
             "open when this ticket was closed; what to check is in the text below.\n") if live_check else ""
    return f"""## Open again: carry this to kipi-system

The change is built and merged in a project's repo, on files kipi-system owns. The next fleet sync writes kipi-system's version over it.

## Definition of Ready

* **Files:**
{files}* **The work, oldest first:**
{show}* **Do:** carry it, do not design it again. Change only what does not fit every project.
* **If it belongs to that one project only:** put kipi-system's bytes back there, and keep the project's part in a file of its own.
* **Done when:** a kipi-system commit on these files {names}. That is how unlanded-work.py knows it has landed.
{check}* **Not:** client or project names in code, commits or the PR.

Consumer: q-system/.q-system/scripts/linear-worker.sh
Action: carry the work named above to kipi-system in one PR

{keys}

"""


def label_ids(issue: dict) -> dict:
    return {n["name"]: n["id"] for n in (issue.get("labels") or {}).get("nodes") or []}


def judged(issue: dict, row: dict):
    """The row's files that the ladder's RCA names, or None when the ladder did not cancel it."""
    bodies = [c["body"] for c in (issue.get("cancels") or {}).get("nodes") or []]     # READ asks for its words
    if not bodies:
        return None
    text = ""
    for path in re.findall(LADDER_RCA % re.escape(issue["identifier"].lower()), "\n".join(bodies)):
        try:
            with open(path, encoding="utf-8") as fh:
                text += fh.read()
        except OSError:
            continue        # gone: it names nothing, and the sync holds
    return [f for f in row["files"] if re.search(rf"(?<![\w./-]){re.escape(f)}(?!\.?[\w/-])", text)]


def declined(issue: dict, row: dict) -> bool:
    """One comment names every commit of the row, and it is not this script's own text."""
    return any(all(c[:SHORT] in n["body"] for c in row["commits"]) and key_of("") not in n["body"]
               for n in (issue.get("notes") or {}).get("nodes") or [])


def decide(issue: dict, row: dict, has_tree) -> tuple:
    """(what, why) for one row and its ticket as Linear has it now."""
    state = (issue.get("state") or {}).get("type")
    if state in OPEN:
        # Also when it is open in the project: linear-route.py moves a ticket that names shared
        # files, and one that stays there is about the project's own copy.
        return "waits", f"open in {(issue.get('project') or {}).get('name') or 'no project'}"
    if state == "canceled" and judged(issue, row) is None and declined(issue, row):
        return "declined", f"decided on {issue['identifier']}; the project takes kipi-system's version back"
    if sent(issue, row):
        named = judged(issue, row) if state == "canceled" else None
        if named is None:
            return "rca", "closed again without landing; cap-ladder.py writes the root cause"
        left = [f for f in row["files"] if f not in named]
        return ("unnamed", "the ladder's RCA does not name " + ", ".join(left)) if left else ("decided", "")
    if has_tree(issue):
        return "waits", "worktree-reaper.py removes the old worker tree first"
    if state == "canceled":
        return "rca", "canceled, and nobody judged this work; cap-ladder.py does"
    return "reopen", ""


def to_ladder(sync, issue: dict, row: dict, route) -> bool:
    """Hand a ticket that was closed twice without landing, or canceled, to cap-ladder.py.

    The cap goes first, and the state is started, not backlog: linear-worker.sh does not read a
    cap-out, so from Backlog it would build the ticket again before the ladder's next run. The
    ladder does not look at a closed ticket, so without the state the cap would wait for ever.
    Its first rung writes the RCA and requeues the ticket (linear-sync.py requeue).
    Only the ledger's own writer writes it, and it adds no attempt or round: none was made."""
    why = "sent once, closed without landing" if sent(issue, row) else "canceled, but its work is merged in a project"
    done = subprocess.run([sys.executable, os.path.join(HERE, "attempts-ledger.py"), ledger_path(),
                           "record-capout", issue["identifier"],
                           # No path in here: fable-escalate.py copies this line into the RCA file, and
                           # judged() would then find every file named in an RCA that never spoke of it.
                           f"{why} ({row['commit']}). If it is not carried, the "
                           "RCA names each file of the ticket by its full path"],
                          capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise RuntimeError(f"attempts-ledger: {(done.stderr or done.stdout).strip()[:160]}")
    found = sync.graphql(STARTED, {"t": (issue.get("team") or {}).get("id") or ""})["team"]["states"]["nodes"]
    return bool(found) and send(sync, issue, row, route, min(found, key=lambda n: n.get("position") or 0)["id"])


def send(sync, issue: dict, row: dict, route, state: str) -> bool:
    """One write, so a crash leaves the ticket either as it was or fully moved."""
    change = {"stateId": state}
    if not sent(issue, row):
        found = sync.graphql(PLACES, {"t": (issue.get("team") or {}).get("id") or "", "p": SKELETON_PROJECT, "l": OWNER})
        project = [n["id"] for n in found["team"]["projects"]["nodes"]]
        owner = [n["id"] for n in found["issueLabels"]["nodes"]]
        if not (project and owner):
            return False
        # labelIds is the complete set: what is left out is taken off.
        keep = {i for name, i in label_ids(issue).items() if name not in SPENT_LABELS}
        change.update(projectId=project[0], labelIds=sorted(keep | {owner[0]}),
                      description=carry_text(row, LIVE_CHECK in label_ids(issue))
                      + route.with_repo_line(issue.get("description"), SKELETON_PROJECT))
    res = (sync.graphql(sync.ISSUE_UPDATE, {"id": issue["id"], "input": change}) if state else None) or {}
    return bool((res.get("issueUpdate") or {}).get("success"))


def read_issue(sync, row: dict, ticket: str) -> dict:
    return (sync.graphql(READ, {"id": ticket, "key": key_of(row["commit"]), "cancel": LADDER_CANCEL,
                                "short": row["commit"][:SHORT]}) or {}).get("issue") or {}


def original_of(issue: dict) -> str:
    """The ticket a duplicate repeats. It is closed for good, so that one gets worked, and carried."""
    if (issue.get("state") or {}).get("type") != "duplicate":
        return ""
    return next((r["relatedIssue"]["identifier"] for r in issue["relations"]["nodes"] if r["type"] == "duplicate"), "")


def ticket_of(sync, row: dict) -> dict:
    """The ticket that stands for the row: its own, or the one that ticket repeats."""
    issue = read_issue(sync, row, row["ticket"] or CLASS_TICKET)
    original = original_of(issue)
    return read_issue(sync, row, original) if original else issue


def replaceable(repo: str, ref: str, path: str, skeleton: str, sync) -> str:
    """The last commit on `path` at ref when nothing in it would be lost, else ""."""
    tickets: dict = {}
    for ticket, commit, _when in work_on(repo, ref, path, skeleton):
        if not ticket:
            return ""
        tickets.setdefault(ticket, []).append((commit, path))
    for ticket, work in tickets.items():
        issue = ticket_of(sync, row_of(ticket, work))
        row = still_open(skeleton, issue, row_of(ticket, work))
        if row and not ((issue.get("state") or {}).get("type") == "canceled" and sent(issue, row) and judged(issue, row)):
            return ""
    return skeleton_bytes.git(repo, "log", "-1", "--format=%H", ref, "--", path).strip()


def settle(row: dict, sync, route, skeleton: str, apply: bool) -> dict:
    """The row with what happened to it. `what` is a word from the docstring's list, or landed,
    tell/told (no ticket in the commit) or refused (a write or read that Linear turned down)."""
    if row.get("paused"):
        return dict(row, what="paused", why="its registry row says so")

    issue = ticket_of(sync, row)
    if not issue:
        return dict(row, what="refused", why=f"Linear has no {row['ticket'] or CLASS_TICKET}")
    if row["ticket"]:
        row = dict(row, ticket=issue["identifier"])
        left = still_open(skeleton, issue, row)
        if not left:
            return dict(row, what="landed", why="its ticket was sent with this work, and its carry is there")
        row = left
    # Closed, the class ticket gives a commit without a ticket nobody. Then it goes the way of any
    # closed ticket, further down.
    if not row["ticket"] and (issue.get("state") or {}).get("type") in OPEN:
        if (issue.get("comments") or {}).get("nodes") or sent(issue, row):
            return dict(row, what="waits", why=f"told on {CLASS_TICKET}")
        done = not apply or sync._comment(issue["id"], "No ticket is named by the commit.\n\n" + carry_text(row))
        return dict(row, what=("told" if apply else "tell") if done else "refused",
                    why=f"no ticket in the commit; {CLASS_TICKET}")
    what, why = decide(issue, row, route.has_worker_tree)
    if what == "reopen" and apply:
        state = sync.reopen_state_id((issue.get("team") or {}).get("id") or "")
        what = "reopened" if send(sync, issue, row, route, state) else "refused"
    elif what == "rca" and apply:
        what = "sent to rca" if to_ladder(sync, issue, row, route) else "refused"
    return dict(row, what=what, why=why)


def show(registry: str, commit: str) -> int:
    for _name, path, _paused in projects(registry):
        try:
            sys.stdout.write(skeleton_bytes.git(path, "show", commit + "^{commit}", "--"))
            return 0
        except RuntimeError:
            continue
    print(f"no registered project has {commit}", file=sys.stderr)
    return 1


def main(argv=None, sync=None, route=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--registry", default=None)
    ap.add_argument("--skeleton", default=skeleton_bytes.SKELETON)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--apply", action="store_true", help="write to Linear (default: report only)")
    ap.add_argument("--no-fetch", action="store_true", help="judge the refs as they are on disk")
    ap.add_argument("--show", metavar="COMMIT")
    ap.add_argument("--released", metavar="REPO")
    ap.add_argument("paths", nargs="*", help="with --released")
    a = ap.parse_args(argv)
    if a.released:
        try:
            sync = sync or _sibling("linear-sync")
            found = [(replaceable(a.released, "HEAD", p, a.skeleton, sync), p) for p in a.paths]
        except Exception as exc:  # noqa: BLE001 -- no answer releases nothing
            print(f"unlanded-work: no answer ({str(exc)[:200]})", file=sys.stderr)
            return 1
        for commit, path in found:
            if commit:
                print(f"{commit}\t{path}")
        return 0
    if not a.registry:
        import linear_registry
        a.registry = linear_registry.default_registry_path()
    if a.show:
        return show(a.registry, a.show)
    rows, unread = collect(a.registry, a.skeleton, not a.no_fetch)
    if rows:
        sync, route = sync or _sibling("linear-sync"), route or _sibling("linear-route")
    settled = []
    for row in rows:
        try:
            settled.append(settle(row, sync, route, a.skeleton, a.apply))
        except Exception as exc:  # noqa: BLE001 -- one refused read must not hide the other rows
            settled.append(dict(row, what="refused", why=str(exc)[:200]))
    if a.json:
        print(json.dumps({"rows": settled, "unread": unread}, indent=2))
    else:
        for r in settled:
            print(f"{r['what']:9} {r['ticket'] or '-':9} {r['commit']} {r['repo']}: "
                  f"{', '.join(r['files'])}" + (f" ({r['why']})" if r["why"] else ""))
        for u in unread:
            print(f"NOT READ  {u['repo']}: {u['why']}")
        print(f"unlanded-work: {len(settled)} commit(s), {len(unread)} project(s) not read"
              + ("" if a.apply else "; report only, --apply writes"))
    return 1 if unread or any(r["what"] == "refused" for r in settled) else 0


if __name__ == "__main__":
    sys.exit(main())

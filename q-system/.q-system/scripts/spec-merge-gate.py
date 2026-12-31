#!/usr/bin/env python3
"""A PR that implements a dsse issue spec does not merge until that spec reads closed.

    spec-merge-gate.py [<pr-number> | --run-head SHA] [--dir <checkout>] [--road [--post NAME]]

THE ROAD (ASK-3829). Five questions: the PR brings its own order; the order reads closed; the PR adds a close receipt
with verified_at, reviewed_at and findings_triaged_at; every changed file is inside the allowed files; only records
changed after the receipt's commit. Not proven is WAITING: 0 GREEN, 2 WAITING, 3 WAITING (GitHub/judge gave no answer).

A project PR with no order of its own is GREEN when every change is copied from one merged kipi-system commit,
overwrites no project edit and deletes nothing kipi-system still has. If that cannot be told it waits.

Run from (or with --dir) a checkout of the PR's repo; gh resolves the repo there.
Exit 0: allowed (silent). Exit 2: refused, one line on stdout naming the spec.
Exit 3: could not tell (a gh read failed). Every caller treats non-zero as no merge.

WHY (ASK-4947). chief PR #395 merged on 2026-11-14 while its spec
`.prd-os/issues/gs-runtime-checkout.md` still read `status: in-progress`.
kipi-dsse /issue-start (depends_on, kipi-dsse #745) then refused every issue that
depended on it, until a separate closeout PR (#433) closed the spec. No fleet merge
site looked at the spec. This is the one check they all call: pr-owner.py's
gh_write, pr-verdict-lib.sh's automerge_arm (linear-worker.sh, converge.sh,
rearm-degraded-approvals.sh) and lessons-daily.sh.

WHICH SPECS A PR IMPLEMENTS
- A spec file in the PR's diff, unless the diff removes it.
- A spec whose id the branch name or the title names, as a whole token.
- A spec whose id the body names, but only when it reads in-progress (or any
  status other than open or closed). A body cites specs it does not implement:
  "depends on X" (closed already) and "follow-up filed as Y" (open). Refusing on
  those would hold every PR that links a follow-up. An in-progress spec named in a
  body is the #395 shape exactly (its body named `gs-runtime-checkout`).

THE SPLIT EXEMPTION. /prd-split files new specs as `status: open` in a PR that
touches nothing but `.prd-os/`. A spec in the diff that reads open is not being
implemented when the PR is .prd-os-only, or when this PR adds the file (a code PR
filing its follow-up). An open spec the branch or title names is still refused:
that PR says it implements it.

THE RUN STEP (ASK-4947, reopened 2026-12-23). A `run_step` runs in the deployed checkout, so it can
only run after the merge. The close refused without it and this gate refused without the close, so
six PRs went round the gate by the plain merge command. Now the close happens before the merge and
its receipt says `after_the_merge: pending`. A spec that this PR closes and that has a run step
therefore needs a close receipt in this PR that says either that, or that the step ran. `closed`
typed into the file is refused, and an in-progress spec is refused as before.

ONE ORDER PER PR (ASK-4947). ASK-7444 had four open PRs on one order file. Once the first had closed
it, the next took main in, touched no order, and merged under a scope that was never its own; #1513
and #1558 did that. So a PR of a Linear ticket brings its own order: the ticket's file, reopened on
the branch, or a second file such as ASK-7444-janitor.md, which leaves the first PR's file alone.
Asked with --own-order only, and merge-bypass-gate.py is who asks. The worker's and pr-owner.py's arms do
not ask until the worker opens orders (ASK-3829, step R4). `--road` asks every PR, whoever built it.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
import time
from typing import NamedTuple

SPEC_DIR = ".prd-os/issues/"
TICKET_RE = re.compile(r"^(ASK-\d+)(?:-[\w-]+)?$")
SPEC_RE = re.compile(r"^\.prd-os/issues/([^/]+)\.md$")
RECEIPT_RE = re.compile(r"^\.prd-os/receipts\.d/[^/]+-receipt-[^/]+\.jsonl$")


def spec_status(text: str) -> str:
    """The `status:` value in the leading frontmatter block, or "" when there is none."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    for line in lines[1:]:
        if line.strip() == "---":
            return ""
        m = re.match(r"^status:\s*(\S+)", line)
        if m:
            return m.group(1).strip("'\"").lower()
    return ""


def has_run_step(text: str) -> bool:
    """Does the leading frontmatter block hold a non-empty `run_step:`?"""
    lines = text.splitlines()
    for line in lines[1:] if lines and lines[0].strip() == "---" else []:
        if line.strip() == "---":
            return False
        if line.startswith("run_step:"):
            return line.split(":", 1)[1].strip().strip("'\"") not in ("", "null", "~")
    return False


def last_move(rows: list[dict], spec_id: str) -> dict | None:
    """The newest close or reopen row of this spec. A reopen takes the close before it back, so a
    `closed` typed over a reopened order must not live on the old row (PR #1595 review, major)."""
    def at(r: dict) -> tuple:
        return max(str(r.get("closed_at") or ""), str(r.get("reopened_at") or "")), bool(r.get("reopened_at"))
    mine = [r for r in rows if isinstance(r, dict) and r.get("issue_id") == spec_id and at(r)[0]]
    return max(mine, key=at) if mine else None


def run_said(rows: list[dict], spec_id: str) -> bool:
    """Does the last move of this spec close it, and say that its step ran or waits for the merge?"""
    last = last_move(rows, spec_id) or {}
    return last.get("after_the_merge") == "pending" or isinstance(last.get("ran_evidence"), dict)


def ticket_of(spec_id: str) -> str:
    """ASK-7444 for ASK-7444.md and for ASK-7444-janitor.md, "" for an order of no Linear ticket."""
    m = TICKET_RE.match(spec_id)
    return m.group(1) if m else ""


def names(text: str, spec_id: str) -> bool:
    """True when spec_id appears in text as a whole token (ids carry - and _).

    Case-insensitive (PR #816 review, finding 4): linear-worker.sh lowercases the
    issue into its branch (sana/ask-1810) while 19 specs here are named ASK-1810.md,
    so a case-sensitive match missed the branch half for every worker PR.
    """
    return re.search(r"(?<![\w-])" + re.escape(spec_id) + r"(?![\w-])", text or "", re.IGNORECASE) is not None


def verdict(pr: dict, files: list[tuple[str, str]], spec_ids: set[str], read_status,
            run_unsaid=lambda sid: False, own_order: bool = False) -> str:
    """"" when the PR may merge, else the refusal line. Pure: read_status(id) -> status str.
    run_unsaid(id) -> True when this PR closes a spec with a run step and no receipt names the run.
    own_order: refuse a PR of a ticket whose order another PR closed (see ONE ORDER PER PR).

    pr: {"number", "head", "branch", "title", "body"}. files: (status, path) from the
    PR's file list, status as GitHub names it (added, modified, removed, renamed).
    spec_ids: the spec ids that exist at the PR head.
    """
    prd_only = bool(files) and all(p.startswith(".prd-os/") for _, p in files)
    in_diff: dict[str, str] = {}
    for st, path in files:
        m = SPEC_RE.match(path)
        if m and st != "removed":
            in_diff[m.group(1)] = st
    named = {s for s in spec_ids if names(pr.get("branch", ""), s) or names(pr.get("title", ""), s)}
    # A second order of a named ticket is this PR's own, so it is named too: `open` does not pass.
    # It stands in for the ticket's first order, and for no other order that the title names. For a
    # session only: unasked, the worker's arm let a PR go while the ticket's order was in progress.
    own = {s for s in in_diff if own_order and ticket_of(s) and (ticket_of(s) in named or s in named)}
    covered = {ticket_of(s) for s in own} - set(in_diff)
    named = (named - covered) | own
    in_body = {s for s in spec_ids if names(pr.get("body", ""), s)} - named - set(in_diff) - covered

    bad = []
    for sid in sorted(set(in_diff) | named | in_body):
        status = read_status(sid)
        if status == "closed":
            if sid in in_diff and run_unsaid(sid):
                bad.append(f"{SPEC_DIR}{sid}.md reads closed, but it has a run_step and no close receipt "
                           "in this PR says `ran` or `after_the_merge: pending`")
            elif own_order and sid in named and sid not in in_diff and ticket_of(sid) and not prd_only:
                bad.append(f"{SPEC_DIR}{sid}.md reads closed, but another PR closed it, so nothing checked "
                           f"this PR's scope. Reopen it here (issue_runner.py reopen {sid} --reason ...), or "
                           f"give this PR its own order, {SPEC_DIR}{sid}-<word>.md")
            continue
        if sid in in_body and status == "open":
            continue
        if sid in in_diff and sid not in named and status == "open" and (prd_only or in_diff[sid] == "added"):
            continue
        bad.append(f"{SPEC_DIR}{sid}.md reads status: {status or '(none)'}")
    if not bad:
        return ""
    return (f"spec-merge-gate: REFUSED PR #{pr['number']} at {pr['head'][:8]}: " + "; ".join(bad)
            + ". Close the spec (/issue-closeout) on this branch, then merge.")


# ---------------------------------------------------------------- gh reads


class CannotTell(Exception):
    pass


def gh(args: list[str], cwd: str, until: float | None = None) -> str:
    timeout = 60 if until is None else max(0.05, until - time.monotonic())
    try:
        p = subprocess.run(["gh"] + args, capture_output=True, text=True, timeout=timeout, cwd=cwd,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CannotTell(f"gh {' '.join(args[:2])} could not run ({exc})")
    if p.returncode != 0:
        err = " ".join((p.stderr or p.stdout or "").split())[:200]
        if "HTTP 404" in err:
            raise FileNotFoundError(err)
        raise CannotTell(f"gh {' '.join(args[:3])} exited {p.returncode} ({err})")
    return p.stdout


FILE_PAGES = 30   # GitHub lists the first 3000 files of a PR, a hundred a page, and no more


def check(n: str, cwd: str, own_order: bool = False, until: float | None = None) -> tuple[int, str]:
    """(exit code, line). `until` is a time.monotonic() at which every call to GitHub ends, for
    merge-bypass-gate.py, which has five seconds for everything."""
    # A REPO WITH NO SPEC DIR HAS NO SPEC TO HOLD. Asked of the checkout, with no
    # gh call: most fleet repos and every fake-gh test repo have no .prd-os/issues,
    # and a gh round trip there could only fail closed on a question with no
    # subject. Edge kept on purpose: a PR that creates a repo's first spec dir is
    # judged on the next repo that has one, since its new specs are added and open.
    if not os.path.isdir(os.path.join(cwd, SPEC_DIR)):
        return 0, ""
    # SIDE BY SIDE (ASK-4947). One call after the other took 3.6 to 4.6 s at load 73 on 2026-12-23,
    # and merge-bypass-gate.py had 4 s for everything: it let five real PRs with an open order
    # through, each time because this gate had not answered yet.
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=FILE_PAGES)
    asked: dict = {}

    def ask(*args: str):
        if args not in asked:
            asked[args] = pool.submit(gh, list(args), cwd, until)
        return asked[args]

    try:
        def files_at(page: int):
            return ask("api", f"repos/{{owner}}/{{repo}}/pulls/{n}/files?per_page=100&page={page}",
                       "--jq", ".[] | [.status, .filename] | @tsv")

        files_at(1)
        view = json.loads(ask("pr", "view", n, "--json",
                              "number,headRefOid,headRefName,title,body,baseRefName,changedFiles").result() or "{}")
        # ALL PAGES AT ONCE. `--paginate` reads them one after the other: 10 s for the 2519 files of a
        # sync PR on 2026-12-31, over merge-bypass-gate.py's 3.2 s, so no big sync PR could merge.
        pages = min(FILE_PAGES, max(1, -(-int(view.get("changedFiles") or 0) // 100)))
        for page in range(2, pages + 1):
            files_at(page)
        head = view.get("headRefOid") or ""
        if not head:
            raise CannotTell(f"gh pr view {n} gave no head commit")
        listing_at = ask("api", f"repos/{{owner}}/{{repo}}/contents/.prd-os/issues?ref={head}", "--jq", ".[].name")
        files = [tuple(line.split("\t", 1)) for page in range(1, pages + 1)
                 for line in files_at(page).result().splitlines() if "\t" in line]

        def text_at(path: str, ref: str):
            return ask("api", "-H", "Accept: application/vnd.github.raw",
                       f"repos/{{owner}}/{{repo}}/contents/{path}?ref={ref}")

        # What the rules below read for a spec this PR changes. Asked now, read there.
        for st, path in files:
            if st != "removed" and SPEC_RE.match(path):
                text_at(path, head)
                text_at(path, view.get("baseRefName") or "main")
            elif st == "added" and RECEIPT_RE.match(path):
                text_at(path, head)
        try:
            listing = listing_at.result()
        except FileNotFoundError:
            listing = ""  # no spec dir at the head: nothing to implement
        spec_ids = {x[:-3] for x in listing.split() if x.endswith(".md")}

        def raw_at(path: str, ref: str) -> str:
            return text_at(path, ref).result()

        def read_status(sid: str) -> str:
            try:
                return spec_status(raw_at(f"{SPEC_DIR}{sid}.md", head))
            except FileNotFoundError:
                return "missing"

        def run_unsaid(sid: str) -> bool:
            if not has_run_step(raw_at(f"{SPEC_DIR}{sid}.md", head)):
                return False
            rows = []
            for st, path in files:
                if st == "added" and RECEIPT_RE.match(path):
                    rows += [json.loads(line) for line in raw_at(path, head).splitlines() if line.strip()]
            if last_move(rows, sid):
                return not run_said(rows, sid)
            # No row here. An edit of a spec the base already holds as closed closes nothing.
            try:
                return spec_status(raw_at(f"{SPEC_DIR}{sid}.md", view.get("baseRefName") or "main")) != "closed"
            except FileNotFoundError:
                return True

        pr = {"number": n, "head": head, "branch": view.get("headRefName") or "",
              "title": view.get("title") or "", "body": view.get("body") or ""}
        why = verdict(pr, files, spec_ids, read_status, run_unsaid, own_order)
    except (CannotTell, FileNotFoundError, ValueError) as exc:
        return 3, f"spec-merge-gate: COULD NOT TELL for PR #{n}, so no merge: {exc}"
    finally:
        pool.shutdown(cancel_futures=True)   # no call of this check outlives its answer
    return (2, why) if why else (0, "")


RECORDS_RE = re.compile(r"^\.prd-os/(?:receipts\.jsonl$|issues/|prds/|reviews/|receipts\.d/|findings/)")
GATE_RE = re.compile(r"^\.prd-os/gates\.d/[^/]+-gate-[^/]+\.jsonl$")
MANIFEST_RE = re.compile(r"^(plugins/[^/]+/)\.claude-plugin/plugin\.json$")
RECEIPT_FIELDS = ("verified_at", "reviewed_at", "findings_triaged_at")
Reviewed = NamedTuple("Reviewed", [("order", str), ("closed_at", str), ("scope", dict), ("change", tuple)])

class Hub:
    def __init__(self, cwd, main):
        self.cwd, self.main, self.cache = cwd, main, {}
    def ask(self, *args):
        if args not in self.cache: self.cache[args] = gh(list(args), self.cwd)
        return self.cache[args]
    def compare(self, a, b):
        return json.loads(self.ask("api", f"repos/{{owner}}/{{repo}}/compare/{a}...{b}"))
    def tree(self, sha):
        answer = json.loads(self.ask("api", f"repos/{{owner}}/{{repo}}/git/trees/{sha}?recursive=1"))
        if answer["truncated"]: raise CannotTell(f"tree {sha} was truncated")
        return {r["path"]: (r["mode"], r["sha"]) for r in answer["tree"] if r["type"] != "tree"}
    def text(self, entry):
        return self.ask("api", "-H", "Accept: application/vnd.github.raw",
                        f"repos/{{owner}}/{{repo}}/git/blobs/{entry[1]}")
    def own(self, sha):
        answer = self.compare(self.main, sha)
        old, new = self.tree(answer["merge_base_commit"]["sha"]), self.tree(sha)
        changes = {p: (old.get(p), new.get(p)) for p in old.keys() | new.keys() if old.get(p) != new.get(p)}
        return changes, {f["filename"]: f.get("patch") for f in answer["files"]}

def new_receipt_rows(hub, now):
    """Return the JSON rows this PR adds to either kind of receipt file."""
    rows = []
    for path, (old, new) in now[0].items():
        if new and (path == ".prd-os/receipts.jsonl" or re.fullmatch(r"\.prd-os/receipts\.d/[^/]+\.jsonl", path)):
            previous = set(hub.text(old).split("\n")) if old else set()
            rows += [json.loads(x) for x in hub.text(new).split("\n") if x.strip() and x not in previous]
    return rows

def review_order(hub, path, now, rows, code, head, frontmatter, foreign):
    """Return why one changed order waits, "" when it does not apply, or its reviewed state."""
    old, text = now[0][path][0], hub.text(now[0][path][1])
    front, status, sid = frontmatter(text), spec_status(text), SPEC_RE.fullmatch(path).group(1)
    if status == "open" and (old is None or not code): return ""
    if status != "closed": return f"{path} reads status: {status or '(none)'}"
    row = last_move(rows, sid)
    if not row or not row.get("closed_at"):
        named = any(isinstance(r, dict) and r.get("issue_id") == sid for r in rows)
        if old and spec_status(hub.text(old)) == "closed" and not named:
            foreign.append(path)
            return ""
        return f"{sid} reads closed and this PR adds no close receipt for it"
    missing = [k for k in RECEIPT_FIELDS if not isinstance(row.get(k), str) or not row.get(k).strip()]
    if missing: return f"{sid} close receipt lacks text in {', '.join(missing)}"
    if has_run_step(text) and not run_said(rows, sid):
        return (f"{path} reads closed, but it has a run_step and no close receipt in this PR says `ran` or "
                "`after_the_merge: pending`")
    if (not isinstance(sha := row.get("commit_sha"), str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha)
            or hub.compare(sha, head)["status"] not in ("ahead", "identical")
            or hub.compare(hub.main, sha)["ahead_by"] <= 0): return f"{sid}: the reviewed commit is not in this PR"
    at_review = hub.tree(sha)
    # The order is a record and may change after review, so its allowed files are read at the reviewed commit.
    review = frontmatter(hub.text(at_review[path])) if path in at_review else {}
    if path not in at_review or any(front.get(k) != review.get(k) for k in ("allowed_files", "disallowed_files", "bypass_check")):
        return f"{sid}: its allowed files or its bypass_check changed after the review"
    return Reviewed(path, row["closed_at"], front, hub.own(sha))

def same_change(hub, path, reviewed, now):
    """Same entries, or the same patch and modes and exactly git's clean merge at the head."""
    one, two = reviewed.change[0].get(path, (None, None)), now[0].get(path, (None, None))
    # A merge of main moves the lines but not the PR's own patch, so @@ lines are reduced.
    a, b = [None if text is None else "\n".join("@@" if x.startswith("@@") else x for x in text.split("\n"))
            for text in (reviewed.change[1].get(path), now[1].get(path))]
    modes = tuple(x[0] if x else None for x in one) == tuple(x[0] if x else None for x in two)
    if one == two: return True
    if not (modes and a is not None and a == b) or one[0] == two[0] or not all(one + two): return False
    base, ours, theirs, wanted = [hub.text(x) for x in (one[0], one[1], two[0], two[1])]
    try:
        with tempfile.TemporaryDirectory() as d:
            for name, text in (("base", base), ("ours", ours), ("theirs", theirs)):
                with open(os.path.join(d, name), "w") as f: f.write(text)
            p = subprocess.run(["git", "merge-file", "-p", "--quiet", *[os.path.join(d, x) for x in ("ours", "base", "theirs")]],
                               capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CannotTell(f"git merge-file could not run ({exc})")
    return p.returncode == 0 and p.stdout == wanted

def version_only(path, change):
    """Is an existing plugin manifest's entire patch only its version number?"""
    pair, patch = change
    lines = [] if patch is None else [x for x in patch.split("\n") if x.startswith(("+", "-"))]
    return bool(MANIFEST_RE.fullmatch(path) and pair[0] and pair[1] and lines
                and all(re.fullmatch(r'[+-]\s*"version":\s*"[^"]*",?', x) for x in lines))

def own_gate(hub, path, pair, good, decode):
    """Is this the standing gate that the close of a good order registers, with that order's own command?
    The close writes it after the reviewed commit (PRs 1494 and 1508), and CI runs the command later."""
    if not GATE_RE.match(path) or pair[0] or not pair[1]:
        return False
    row = json.loads(hub.text(pair[1]))
    return any(SPEC_RE.fullmatch(o.order).group(1) == row["issue_id"] and o.scope.get("bypass_check")
               and decode(o.scope["bypass_check"]) == row["command"] for o in good)

def judge_files(hub, code, good, now, match):
    """Return every scope or post-review reason raised by the PR's changed files."""
    reasons = []
    def allows(order, path):
        return (any(match(x, path) for x in order.scope.get("allowed_files", []))
                and not any(match(x, path) for x in order.scope.get("disallowed_files", [])))
    for p in code:
        m, change = MANIFEST_RE.fullmatch(p), (now[0][p], now[1].get(p))
        # The pre-commit hook moves the version; issue_runner.py's _out_of_scope forgives that too.
        if (version_only(p, change)
                and any(q != p and q.startswith(m[1]) and any(allows(o, q) for o in good) for q in code)): continue
        allowed = [o for o in good if allows(o, p)]
        if good and not allowed: reasons.append(f"{p} is outside the order's allowed files")
        if allowed and all(not same_change(hub, p, o, now) for o in allowed): reasons.append(f"{p} changed after the review")
    if good:
        newest = max(good, key=lambda o: str(o.closed_at))
        # Files of the newest order that are gone at the head were taken back out after the review.
        reasons += [f"{p} changed after the review" for p in sorted(set(newest.change[0]) - set(now[0]))
                    if not RECORDS_RE.match(p)]
    return reasons

def road(n: str, cwd: str, main: str = "HEAD") -> tuple[int, str]:
    """Judge a PR through GitHub and return its exit code and one-line report. `main`: what to judge it
    against, the default branch or, for road-replay.py, the commit main stood at when the PR was merged."""
    return judge_at_head(n, cwd, main)[:2]

def exact_copy(hub, now) -> str:
    """The kipi-system commit whose files this PR copies, or "" for the normal rule.

    skeleton_bytes.py owns the answer, for the reviewer's lane too. Without this every sync PR of kipi-update.sh
    waited in a project with "no order of its own" (sp-472c13e9). Its settings.json merge is remade through hub.text.
    What fails here is raised, so it is no answer (3) and is asked again: as WAITING (2) one lost call to
    GitHub held a good copy for good (PR 1952, round 1)."""
    sb = runpy.run_path(os.path.join(os.path.dirname(__file__), "skeleton_bytes.py"))
    root, git = sb["SKELETON"], sb["git"]
    try:
        url = git(root, "remote", "get-url", "origin").strip().rstrip("/").removesuffix(".git")
    except RuntimeError:
        return ""   # these files are no clone, so asking again cannot help
    slug = "/".join(re.split(r"[/:]", url)[-2:])
    # In kipi-system a revert has the bytes of an older commit and would pass. Ids, because a name can change.
    ids = [int(hub.ask("api", f"repos/{r}", "--jq", ".id")) for r in ("{owner}/{repo}", slug)]
    if ids[0] == ids[1]: return ""
    # GitHub's runner checks out one commit, and the answer needs what main ever held.
    if git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
        git(root, "fetch", "-q", "--unshallow", "--filter=blob:none", "origin", "+refs/heads/main:refs/remotes/origin/main")
    # Without this ref skeleton_bytes.py reads HEAD, which nobody may have merged.
    git(root, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main^{commit}")
    def remade(commit):
        pair = now[0].get(sb["SETTINGS"], (None, None))
        if not all(pair): return False   # a new or deleted settings.json is no merge
        old, new = (hub.text(entry) for entry in pair)   # a lost call escapes: no answer, never WAITING or GREEN
        return sb["same_merge"](root, commit, old, new)
    old, new = ({p: " ".join(pair[i]) for p, pair in now[0].items() if pair[i]} for i in (0, 1))
    return sb["copy_of"](old, new, {p: " ".join(entry) for p, entry in hub.tree(hub.main).items()}, root, remade)[0]

def judge_at_head(n: str, cwd: str, main: str = "HEAD") -> tuple[int, str, str]:
    """road(), and the head it judged. "" when GitHub did not name one."""
    head = ""
    try:
        hub = Hub(cwd, main)
        found = json.loads(hub.ask("pr", "view", n, "--json", "headRefOid")).get("headRefOid")
        if not isinstance(found, str) or not found: raise CannotTell("gh pr view gave no head commit")
        head, now = found, hub.own(found)
        code, rows, other = sorted(p for p in now[0] if not RECORDS_RE.match(p)), new_receipt_rows(hub, now), []
        runner = runpy.run_path(os.path.dirname(__file__) + "/../../../plugins/kipi-dsse/scripts/issue_runner.py")
        orders = [review_order(hub, p, now, rows, code, head, runner["_parse_frontmatter"], other)
                  for p, (old, new) in now[0].items() if SPEC_RE.fullmatch(p) and new is not None]
        good, reasons = [o for o in orders if isinstance(o, Reviewed)], [o for o in orders if isinstance(o, str) and o]
        if not now[0]:
            reasons.append("no change against main, so there is nothing to judge")
        if code and not good and not reasons:
            if commit := exact_copy(hub, now):
                return 0, f"road: GREEN PR #{n} at {head[:8]}: exact copy of kipi-system {commit[:12]}", head
            reasons.append("no order of its own" + (" (closed by another PR: %s)" % ", ".join(other) if other else ""))
        decode = runner["_decode_bypass_check"]
        code = [p for p in code if not own_gate(hub, p, now[0][p], good, decode)]
        reasons += judge_files(hub, code, good, now, runner["_match"])
        words = "; ".join(reasons[:6]) + (f"; and {len(reasons) - 6} more" if len(reasons) > 6 else "")
        if not words: words = "records only" if not code else "every code change is inside its reviewed order"
        return (2 if reasons else 0), f"road: {'WAITING' if reasons else 'GREEN'} PR #{n} at {head[:8]}: {words}", head
    except Exception as exc:
        # WHY: a crashed judge gave no answer, and a red job reads as a failed test.
        return 3, f"road: WAITING PR #{n} at {head[:8]}: {exc}", head

def report(n: str, cwd: str, name: str, only: str = "", last: bool = True) -> tuple[bool, str]:
    """Write the answer as check run `name`, or a commit status for kipi/road. Returns (answered, the job's line).
    `only`: the one head to write on. Not `last`: what GitHub did not let us read is not written yet.

    WHY neutral for WAITING (ASK-3829, step C1). A name ending in -report is only a report, so WAITING
    stays completed + neutral. Any other name gets an unfinished check run, because GitHub counts neutral as passed.
    WHY a commit status for kipi/road (step C4). Required from GitHub Actions, GitHub never counted the check run
    that the job's token posted, and it did count the status (proof on a throwaway branch, 2026-12-28). The newest
    status counts, so WAITING writes pending over an older green. Check readers skip the road names:
    pr-owner.py's ci_state, light_ci_state in pr-review-agent.sh, and ci-redrive.py's is_not_ci."""
    code, line, head = judge_at_head(n, cwd)
    if not head:
        return False, f"{line}\n::warning::road: no head to write on, so nothing was written"
    if code == 3 and not last:
        return False, line
    try:
        # Read again: the judge takes seconds, and a push may have landed since it read the head.
        if only and (head != only or Hub(cwd, "HEAD").ask("pr", "view", n, "--json", "headRefOid").find(only) < 0):
            return True, f"{line}\nroad: a push came in, so nothing was written; verify's end on the new head asks again"
        if name == "kipi/road":
            env = os.environ
            run = ["-f", "target_url={GITHUB_SERVER_URL}/{GITHUB_REPOSITORY}/actions/runs/{GITHUB_RUN_ID}".format_map(env)
                   ] if "GITHUB_RUN_ID" in env else []   # fake() in road-repair.py proves a green by this run
            gh(["api", f"repos/{{owner}}/{{repo}}/statuses/{head}", "-f", f"state={'success' if code == 0 else 'pending'}",
                "-f", "context=kipi/road", *run, "-f", f"description={line[:140]}"], cwd)
        else:
            answer = (["-f", "status=completed", "-f", f"conclusion={'success' if code == 0 else 'neutral'}"]
                      if code == 0 or name.endswith("-report") else ["-f", "status=in_progress"])
            gh(["api", "repos/{owner}/{repo}/check-runs", "-f", f"name={name}", "-f", f"head_sha={head}",
                *answer, "-f", f"output[title]={line[:120]}", "-f", f"output[summary]={line}"], cwd)
    except (CannotTell, FileNotFoundError) as exc:
        return False, f"{line}\n::warning::road: the answer could not be written: {exc}"
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:   # road.yml's last step runs only after a green
            f.write(f"green={'true' if name == 'kipi/road' and code == 0 else 'false'}\n")
    return code != 3, line


PAUSE = 10


def report_commit(sha: str, cwd: str, name: str, tries: int = 3) -> int:
    """Judge the open pull requests into the default branch whose head is `sha`. 75 when GitHub did not answer:
    road.yml shows that step as failed, so a run without an answer can be told from one with."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        print("::warning::road: --run-head is no commit id, so nothing was asked")
        return 0
    for left in reversed(range(tries)):
        try:
            # Not github.event.workflow_run.pull_requests: GitHub leaves that empty for a fork.
            rows = [x.split("\t") for x in gh(
                ["api", "--paginate", "repos/{owner}/{repo}/pulls?state=open&per_page=100", "--jq",
                 ".[] | [.number, .head.sha, .base.ref, .base.repo.default_branch] | @tsv"], cwd).splitlines()]
            found = [n for n, head, base, default in rows if head == sha and base == default]
            said = [report(n, cwd, name, sha, not left) for n in found]
            print("\n".join(line for _, line in said) or f"road: {sha} is no open pull request's head, nothing written")
            if all(done for done, _ in said):
                return 0
        except (CannotTell, FileNotFoundError, ValueError) as exc:
            print(f"::warning::road: the open pull requests could not be read: {exc}")
        time.sleep(PAUSE if left else 0)
    return 75


def in_ci(n: str, rc: int, line: str, armed: bool) -> tuple[int, str]:
    """The required `verify` job's answer: red only when auto-merge is on and the gate refuses.

    WHY (ASK-4947). Auto-merge asks nobody. PR #1595 was armed after its close and then reopened,
    and two approvals would have merged it with an open order. Unarmed stays green, because the
    review comes before the close, and pr-owner.py and others read a red check as a failed test.
    What it cannot read is green too: a fault here would stop every merge."""
    if rc == 0:
        return 0, f"spec-merge-gate: PR #{n} holds no open work order"
    if rc != 2:
        return 0, f"not checked, and this check passes: {line}"
    if not armed:
        return 0, f"auto-merge is off, so this check passes for now: {line}"
    return 1, (f"NOT A TEST FAILURE. Auto-merge is on for PR #{n} and its work order is open, so GitHub would "
               f"merge it that way. Next step: close the order on this branch and push.\n{line}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pr", nargs="?")
    ap.add_argument("--dir", default=".")
    ap.add_argument("--ci-armed", choices=("true", "false"),
                    help="in the verify job: is auto-merge on for this PR, as the event says")
    ap.add_argument("--road", action="store_true", help="judge the PR through GitHub, without a checkout")
    ap.add_argument("--post", metavar="NAME", help="with --road: write this check run (a commit status for kipi/road); "
                    "exit 0, or 75 when GitHub did not answer")
    ap.add_argument("--run-head", metavar="SHA", help="with --road --post: judge open PRs at this head")
    ap.add_argument("--own-order", action="store_true",
                    help="a session asks: an order that another PR closed does not count")
    a = ap.parse_args(argv)
    if (a.pr is None) == (a.run_head is None):
        ap.error("give exactly one of pr and --run-head")
    if a.run_head is not None and not (a.road and a.post):
        ap.error("--run-head needs --road and --post")
    if a.run_head is not None:
        return report_commit(a.run_head, a.dir, a.post)
    # lessons-daily.sh holds the PR as the URL gh pr create printed.
    m = re.fullmatch(r"https://github\.com/[^/]+/[^/]+/pull/(\d+)/?", a.pr)
    if m:
        a.pr = m.group(1)
    if not a.pr.isdigit():
        print(f"spec-merge-gate: '{a.pr}' is not a PR number, so no merge")
        return 3
    if a.post and not a.road:
        ap.error("--post needs --road")
    if a.road and a.post:
        # The first repair of this fault covered --run-head only, and this way in still ended with 0.
        done, line = report(a.pr, a.dir, a.post)
        print(line)
        return 0 if done else 75
    if a.road:
        rc, line = road(a.pr, a.dir)
        print(line)
        return rc
    rc, line = check(a.pr, a.dir, a.own_order)
    if a.ci_armed:
        rc, line = in_ci(a.pr, rc, line, a.ci_armed == "true")
    if line:
        print(line)
    return rc


if __name__ == "__main__":
    sys.exit(main())

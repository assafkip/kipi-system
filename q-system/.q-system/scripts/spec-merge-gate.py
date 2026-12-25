#!/usr/bin/env python3
"""A PR that implements a dsse issue spec does not merge until that spec reads closed.

    spec-merge-gate.py <pr-number> [--dir <checkout>]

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
Asked with --own-order only, and merge-bypass-gate.py is who asks: a session can bring an order. An
unattended build writes none, so the worker and pr-owner.py would hold its PR with nobody to act.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import time

SPEC_DIR = ".prd-os/issues/"
TICKET_RE = re.compile(r"^(ASK-\d+)(?:-[\w-]+)?$")
SPEC_RE = re.compile(r"^\.prd-os/issues/([^/]+)\.md$")
RECEIPT_RE = re.compile(r"^\.prd-os/receipts\.d/[^/]+-receipt-[^/]+\.jsonl$")
LEGACY_RECEIPTS = ".prd-os/receipts.jsonl"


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


def legacy_appended(old: str, new: str) -> list[dict]:
    """Rows this PR appended to a legacy ledger; the base bytes are an exact prefix, never rewritten."""
    if (old and not old.endswith("\n")) or not new.startswith(old):
        raise ValueError("the legacy receipt ledger does not extend its base")
    added = new[len(old):]
    if not added:
        return []
    if not added.endswith("\n"):
        raise ValueError("the legacy receipt ledger has a partial line")
    rows = []
    for line in added.splitlines():
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError("the legacy receipt ledger has a line that is no receipt")
        rows.append(row)
    return rows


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
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=8)
    asked: dict = {}

    def ask(*args: str):
        if args not in asked:
            asked[args] = pool.submit(gh, list(args), cwd, until)
        return asked[args]

    try:
        files_at = ask("api", "--paginate", f"repos/{{owner}}/{{repo}}/pulls/{n}/files",
                       "--jq", ".[] | [.status, .filename] | @tsv")
        view = json.loads(ask("pr", "view", n, "--json", "number,headRefOid,headRefName,title,body,baseRefName")
                          .result() or "{}")
        head = view.get("headRefOid") or ""
        if not head:
            raise CannotTell(f"gh pr view {n} gave no head commit")
        listing_at = ask("api", f"repos/{{owner}}/{{repo}}/contents/.prd-os/issues?ref={head}", "--jq", ".[].name")
        files = [tuple(line.split("\t", 1)) for line in files_at.result().splitlines() if "\t" in line]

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
            elif st == "modified" and path == LEGACY_RECEIPTS:
                text_at(path, head)
                text_at(path, view.get("baseRefName") or "main")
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
                elif st == "modified" and path == LEGACY_RECEIPTS:
                    rows += legacy_appended(raw_at(path, view.get("baseRefName") or "main"),
                                            raw_at(path, head))
            if last_move(rows, sid):
                return not run_said(rows, sid)
            # No row here. An edit of a spec the base already holds as closed closes nothing.
            try:
                return spec_status(raw_at(f"{SPEC_DIR}{sid}.md", view.get("baseRefName") or "main")) != "closed"
            except FileNotFoundError:
                return True

        pr = {"number": n, "head": head, "branch": view.get("headRefName") or "",
              "title": view.get("title") or "", "body": view.get("body") or ""}
        # ASK-4947 point 4: title/body can name orders that are not in the diff. Submit those
        # reads now too, so verdict's read_status calls wait on an already-running pool instead
        # of doing one gh round trip after another inside the hook's deadline.
        for sid in spec_ids:
            if any(names(pr[k], sid) for k in ("branch", "title", "body")):
                text_at(f"{SPEC_DIR}{sid}.md", head)
        why = verdict(pr, files, spec_ids, read_status, run_unsaid, own_order)
    except (CannotTell, FileNotFoundError, ValueError) as exc:
        return 3, f"spec-merge-gate: COULD NOT TELL for PR #{n}, so no merge: {exc}"
    finally:
        pool.shutdown(cancel_futures=True)   # no call of this check outlives its answer
    return (2, why) if why else (0, "")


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
    ap.add_argument("pr")
    ap.add_argument("--dir", default=".")
    ap.add_argument("--ci-armed", choices=("true", "false"),
                    help="in the verify job: is auto-merge on for this PR, as the event says")
    ap.add_argument("--own-order", action="store_true",
                    help="a session asks: an order that another PR closed does not count")
    a = ap.parse_args(argv)
    # lessons-daily.sh holds the PR as the URL gh pr create printed.
    m = re.fullmatch(r"https://github\.com/[^/]+/[^/]+/pull/(\d+)/?", a.pr)
    if m:
        a.pr = m.group(1)
    if not a.pr.isdigit():
        print(f"spec-merge-gate: '{a.pr}' is not a PR number, so no merge")
        return 3
    rc, line = check(a.pr, a.dir, a.own_order)
    if a.ci_armed:
        rc, line = in_ci(a.pr, rc, line, a.ci_armed == "true")
    if line:
        print(line)
    return rc


if __name__ == "__main__":
    sys.exit(main())

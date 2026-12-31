#!/usr/bin/env python3
"""Pre-push: an approved head with no red test waits for its merge, not for another push (ASK-7973).

Called from lefthook.yml `pre-push` (use_stdin: true). Session lanes, linear-worker.sh, converge.sh
and pr-restack.py all push through that hook, so this one place answers for all of them.
Test: q-system/.q-system/tests/test_prepush_approved_head.py

WHY. An approval belongs to one commit. A push after it cancels the approval and buys a whole new
review round. Measured 2026-12-24 over 3 days, 149 PRs and 92 later rounds: 20 rounds followed a
read that asked for nothing, with green tests. This rule, run on those 20 pushes, refuses 12 of
them: 335 minutes. "Do not push minors after an approval" was already written down as advice, and
it did not hold.

REFUSED: the PR is open and approved at the commit the branch has on GitHub, no other reviewer
refused that commit, no test on it is red, GitHub says it merges cleanly, and the push changes the PR.

ALLOWED, each because a new read is needed anyway or is not needed at all:
  - the push adds nothing of its own (a clean merge of main, also in a file the PR changes),
  - only the work order's own records change (the close commit, receipts), or a plugin's version,
  - the push settles a conflict with main, or GitHub reports one or has not said yet,
  - a test is red, or another reviewer refused the commit,
  - the work order's own check is red at the approved commit (order_red below),
  - only the answers file changes, and the approved commit's own answers are out of date: the order
    could not close and could not be repaired either (PR 1944),
  - a commit in the push names an open blocker, major or high finding: `Finding: sp-1234abcd`,
  - a commit names a blocker or major on the PR's own file, found after the approval: `Finding: finding-4`,
    from the PR's own work order. Spillover takes no such row (ASK-6892, PR 1948).

A SECOND RULE (ASK-4617). A push waits until each finding in the work order has a committed answer that
fits the pushed code, whatever the head was told: only the one who repairs can renew it (ASK-3829). On a refused
head `issue_runner.py import-review` has to have read the refusal's findings into the order first. A tree with
no work order (a fleet worker, which asks by itself, a restack) is never refused by it.

A PUSH IS NEVER REFUSED ON A GUESS. No record, no answer from GitHub, a commit that is not here:
each one is said on stderr and the push goes through. This saves minutes; it guards no code.

stdin is git's pre-push protocol: "<local ref> <local sha> <remote ref> <remote sha>".
Exit 0 lets the push through, exit 1 refuses it.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ZERO = "0" * 40
GH_TIMEOUT_S = 15
GRAVE = {"blocker", "major", "high"}
FINDING_RE = re.compile(r"^Finding:\s*(sp-[0-9a-f]{8})\s*$", re.M)
ORDER_FINDING_RE = re.compile(r"^Finding:\s*(finding-\d+)\s*$", re.M)
REFUSES = ("REQUEST CHANGES", "BLOCK")
RUNNER = "plugins/kipi-dsse/scripts/issue_runner.py"
# What issue_runner.py writes when it closes an order. `.prd-os/prds/` is NOT here: a plan is text
# a reviewer reads (PR #1623 pushed 164 lines of it after an approval). So are the answers to a review.
ORDER_RE = re.compile(r"^\.prd-os/(issues/[^/]+\.md|receipts\.jsonl|receipts\.d/.+|reviews/(?!.+-answers\.json$).+|gates\.d/.+)$")
# plugin-bump-at-merge.py runs after the last round, on purpose.
VERSION_RE = re.compile(r"^plugins/[^/]+/\.claude-plugin/plugin\.json$")


def _load(name: str, folder: Path = Path(__file__).resolve().parent):
    spec = importlib.util.spec_from_file_location(name, folder / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Unknown(Exception):
    """A fact that could not be read. The push goes through and the message says why."""


def git(root, *args: str) -> str:
    p = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, errors="replace")
    if p.returncode != 0:
        raise Unknown(f"git {args[0]} failed: {p.stderr.strip()[:120]}")
    return p.stdout


def slug_of(url: str) -> str:
    """owner/name, or "" for a remote that is not on GitHub: such a repo has no PR to protect."""
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url.strip())
    return m[1] if m else ""


def approved_records(reviews: Path, slug: str, head: str, approves) -> list[int]:
    """PR numbers whose newest record is a usable approval of exactly this commit."""
    waits = _load("approved_waits")
    out = []
    for p in reviews.glob(f"{slug.replace('/', '_')}__pr-*.verdict.json"):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("usable") is True and waits.approval_head(d) == head and d.get("verdict") in approves:
            out.append(int(re.search(r"__pr-(\d+)\.", p.name)[1]))
    return sorted(out)


def changed_paths(root, base: str, approved: str, new: str) -> set | None:
    """What the push adds to the approved commit and the main it took in, or None when those two conflict.

    git's own merge of the two is the reference, not the PR's diff text: main moving a line next to
    the PR's own change alters that text while the push adds nothing (PR 1669, round 1).
    """
    taken_in = git(root, "merge-base", base, new).strip()
    p = subprocess.run(["git", "-C", str(root), "merge-tree", "--write-tree", "--no-messages", approved, taken_in],
                       capture_output=True, text=True, errors="replace")
    if p.returncode == 1:
        return None
    if p.returncode != 0:
        raise Unknown(f"git merge-tree failed: {p.stderr.strip()[:120]}")
    return set(git(root, "diff", "--name-only", "--no-renames", p.stdout.split()[0], new).splitlines())


def named_grave_finding(root, approved: str, new: str, base: str) -> str:
    """The id of an open blocker, major or high finding that a commit of this push names, or ""."""
    ids = FINDING_RE.findall(git(root, "log", "--format=%B", f"{approved}..{new}", f"^{base}"))
    if not ids:
        return ""
    # The ledger lives in the main checkout, not in a worktree (prd_runner.py `_ledger_root`).
    common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    rows = {}
    try:
        for line in (common.parent / ".prd-os/spillover.jsonl").read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("id") in ids:
                rows.setdefault(r["id"], {}).update(r)
    except OSError:
        return ""
    return next((i for i in ids if rows.get(i, {}).get("severity") in GRAVE and rows[i].get("status") != "resolved"), "")


def order_finding(root: Path, approved: str, new: str, base: str) -> str:
    """The blocker or major that a commit of this push names, recorded for exactly this approved commit in the
    ledger of the PR's own order, on a file the PR changes, and answered; else "". An id is good for one push.
    The PR's committed files name the order: a fleet worker keeps its state outside the tree (PR 1949, round 1)."""
    named = set(ORDER_FINDING_RE.findall(git(root, "log", "--format=%B", f"{approved}..{new}", f"^{base}")))
    if not named:
        return ""
    try:
        own = set(git(root, "diff", "--name-only", "--no-renames", f"{base}...{approved}").splitlines())
        orders = sorted(m[1] for p in own if (m := re.fullmatch(r"\.prd-os/issues/([^/]+)\.md", p)))
        named -= set(ORDER_FINDING_RE.findall(git(root, "log", "--format=%B", approved, f"^{base}")))
        rows = [r for order in orders for r in _ledger(root, "list", order)
                if r.get("id") in named and r.get("issue_id") == order]
        for row in rows:   # `list` reads any JSON; the check the tool makes before it writes a row
            _load("issue_findings", (root / RUNNER).parent)._validate(row, f"{row['issue_id']} {row['id']}")
    except (Unknown, ValueError) as e:
        print(f"approved head: the named finding was not read, {e}", file=sys.stderr)
        return ""
    return next((f"{r['issue_id']} {r['id']}" for r in rows if r["severity"] in GRAVE
                 and r.get("review") == approved and r["disposition"] == "accepted"
                 and re.sub(r":\d+(-\d+)?$", "", r["affected_path"]) in own), "")


def decide(changed: set | None, mergeable: str, ci: str, refused_elsewhere: bool, finding: str) -> str:
    """"" refuses the push; anything else is the reason it goes through."""
    if changed is None:
        return "it settles a conflict with main"
    if not changed:
        return "the PR's own change stays the same, it only takes main in"
    if all(ORDER_RE.match(p) for p in changed):
        return "only the work order's own records change"
    if all(VERSION_RE.match(p) for p in changed):
        return "only a plugin's version changes"
    # GitHub answers UNKNOWN while it computes, each time main moves. That is not "no conflict".
    if mergeable != "MERGEABLE":
        return "GitHub reports a conflict with main, or has not said yet"
    if ci == "red":
        return "a test is red on the approved commit"
    if refused_elsewhere:
        return "another reviewer refused the approved commit"
    if finding:
        return f"a commit names the open finding {finding}"
    return ""


def pr_state(slug: str, number: int) -> dict:
    try:
        p = subprocess.run(["gh", "pr", "view", str(number), "--repo", slug, "--json",
                            "state,headRefName,headRefOid,mergeable,statusCheckRollup"],
                           capture_output=True, text=True, timeout=GH_TIMEOUT_S)
        if p.returncode != 0:
            raise Unknown(f"gh pr view {number} failed: {p.stderr.strip()[:120]}")
        return json.loads(p.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        raise Unknown(f"GitHub gave no answer for PR {number}: {type(e).__name__}") from e


def _open_finding_ids(root: Path, issue_id: str, at: str = "HEAD") -> list[dict]:
    return _ledger(root, "unready", issue_id, "--at", at)


def _ledger(root: Path, verb: str, issue_id: str, *more: str) -> list[dict]:
    """Asked of the ledger's own command: a second copy of its path rule would fail open."""
    p = subprocess.run([sys.executable, str((root / RUNNER).with_name("issue_findings.py")), verb, issue_id, *more],
                       cwd=root, capture_output=True, text=True,
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(root)})
    if p.returncode != 0:
        raise Unknown(f"the findings of {issue_id} could not be listed: {p.stderr.strip()[:120]}")
    return json.loads(p.stdout)


def answers_out_of_date(root: Path, old: str, new: str, changed: set | None) -> str:
    """The reason an answers-only push goes onto an approved commit, "" when there is none. The answers file names
    the order: a fleet worker keeps the order's state outside its tree (PR 1946, round 2)."""
    order = next((m[1] for p in changed or () if (m := re.fullmatch(r"\.prd-os/reviews/(.+)-answers\.json", p))), "")
    own, spec = f".prd-os/reviews/{order}-answers.json", root / f".prd-os/issues/{order}.md"
    if not (order and all(p == own or ORDER_RE.match(p) for p in changed) and (root / RUNNER).is_file()
            and git(root, "rev-parse", "HEAD").strip() == new) \
            or spec.is_file() and re.search(r"(?m)^status:\s*closed", spec.read_text()):
        return ""
    # The close itself rejects a minor that nobody answered.
    rows = [r["id"] for r in _open_finding_ids(root, order, old)
            if r["severity"] not in ("minor", "nit") or r["why"] != "no answer yet"]
    return f"the answers of {', '.join(rows)} are out of date there, so the order cannot close" if rows else ""


def work_order(root: Path, new: str) -> dict | None:
    """The order this tree holds for the pushed commit."""
    state_path = root / ".claude/state/active-issue.json"
    if not (state_path.is_file() and (root / RUNNER).is_file()) or git(root, "rev-parse", "HEAD").strip() != new:
        return None
    try:
        state = json.loads(state_path.read_text())
    except (OSError, ValueError) as e:
        raise Unknown(f"cannot read the work order: {e}") from e
    if not isinstance(state, dict) or not state.get("issue_id"):
        raise Unknown("the work order names no issue")
    return state


def unanswered(root, slug: str, reviews: Path, new: str, old: str) -> tuple[bool, str]:
    """(goes through, reason). A finding is answered, for the code that is pushed, before the repair is
    pushed (ASK-4617)."""
    if not slug:
        return True, ""
    numbers = approved_records(reviews, slug, old, REFUSES)
    number = numbers[-1] if numbers else None
    where = f"PR {number} was refused at {old[:12]}" if numbers else f"{new[:12]} goes onto {old[:12]}"
    state = work_order(root, new)
    if state is None:
        return True, f"{where}; findings not checked, this tree has no work order for the pushed commit" if numbers else ""
    changed = changed_paths(root, "origin/main", old, new)
    if changed is not None and all(ORDER_RE.match(p) or VERSION_RE.match(p) for p in changed):
        return True, ""
    if numbers and state.get("refused_head") != old:
        waits = _load("approved_waits")
        pr = pr_state(slug, number)
        rollup = pr.get("statusCheckRollup") or []
        gate = next((c for c in rollup if c.get("context") == waits.GATE), None)
        linked = next((c for c in rollup if waits.is_reviewer_slot(c.get("context") or c.get("name") or "")
                       and (c.get("state") or "").upper() == "FAILURE"
                       and "issuecomment-" in (c.get("targetUrl") or "")), None)
        if pr.get("state") != "OPEN":
            why = "the PR is not open"
        elif pr.get("headRefOid") != old:
            why = "the PR has moved off the refused head"
        elif gate is None or (gate.get("state") or "").upper() != "FAILURE":
            why = "GitHub does not show the reviewer's refusal"
        elif linked is None:
            why = "GitHub does not link the refusal's comment"
        else:
            return False, (f"{where} and its findings are not in the work order. Run: "
                           f"python3 {RUNNER} import-review --pr {number} --repo {slug}  "
                           "(it exits 2 and lists what to answer)")
        return True, f"{where}; findings not checked, {why}"
    rows = _open_finding_ids(root, state["issue_id"])
    if rows:
        detail = ", ".join(f"{row['id']} ({row['why']})" for row in rows)
        return False, (f"{where}, and {len(rows)} finding(s) are not ready for the close: {detail}. "
                       "Answer each with issue_findings.py set-disposition, accepted with --search "
                       "or rejected with the reason, then push")
    return True, ""


def order_red(root: Path, slug: str, approved: str) -> str:
    """The order's check is no check of the PR, so the rollup stays green when it fails. The order then
    cannot close and the PR cannot merge: a worker built 5 repairs and all 5 pushes were refused here (ASK-3829)."""
    why = "the work order's own check is red on the approved commit"
    # prd_road.py verify leaves one file per refused commit in the git folder all worktrees share.
    if (Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()) / "kipi-order-red" / approved).is_file():
        return why
    folder = (root / RUNNER).parent
    if not (folder / "ticket_passes.py").is_file():
        return ""
    passes = _load("ticket_passes", folder)
    code = passes.code_id(root, approved)
    try:
        # verify's own question, asked of the code: a commit of records only does not make a red run green.
        runs = [r for r in passes.runs_of(slug, code) if r.get("status") == "completed" and r.get("conclusion") != "cancelled"] if code else []
        return f"{why} ({red})" if (red := passes.red_run(slug, runs)) else ""
    except passes.NoAnswer as e:
        if "HTTP 404" in str(e):   # a repo without that workflow
            return ""
        raise Unknown(str(e)) from e


def judge(root, slug: str, reviews: Path, branch: str, new: str, old: str) -> tuple[bool, str]:
    """(goes through, reason). The reason is "" when no approval is on record: the usual push."""
    if not slug:
        return True, ""
    waits = _load("approved_waits")
    for number in approved_records(reviews, slug, old, waits.APPROVES):
        pr = pr_state(slug, number)
        if pr.get("state") != "OPEN" or pr.get("headRefName") != branch or pr.get("headRefOid") != old:
            continue
        rollup = pr.get("statusCheckRollup") or []
        refused = any(waits.is_reviewer_slot(c.get("context") or c.get("name") or "") and
                      (c.get("state") or c.get("conclusion") or "").upper() in ("FAILURE", "ERROR") for c in rollup)
        base = "origin/main"
        changed = changed_paths(root, base, old, new)
        why = (decide(changed, (pr.get("mergeable") or "").upper(), waits.ci_word(rollup), refused,
                      named_grave_finding(root, old, new, base) or order_finding(root, old, new, base))
               or order_red(root, slug, old) or answers_out_of_date(root, old, new, changed))
        if not why:
            return False, f"PR {number} is approved at {old[:12]}; a minor is not repaired here, its order rejects it with the reason (set-disposition ... rejected --after-approval)."
        return True, f"PR {number} is approved at {old[:12]}, and the push goes through: {why}."
    return True, ""


def main() -> int:
    root = Path(git(".", "rev-parse", "--show-toplevel").strip())
    reviews = Path(os.environ.get("KIPI_PR_REVIEWS_DIR") or Path.home() / ".config/kipi/pr-reviews")
    refused = False
    for line in ([] if sys.stdin.isatty() else sys.stdin):
        part = line.split()
        if len(part) != 4 or ZERO in (part[1], part[3]) or not part[2].startswith("refs/heads/"):
            continue
        from_judge = True
        try:
            slug = slug_of(git(root, "config", "--get", "remote.origin.url"))
            ok, why = judge(root, slug, reviews, part[2][len("refs/heads/"):], part[1], part[3])
            from_judge = False
            if why:
                print(f"approved head: {'' if ok else 'REFUSED. '}{why}", file=sys.stderr)
            if not ok:
                refused = True
                print("approved head: a new push cancels the approval and costs a whole review round.\n"
                      "  It goes through when a test is red, GitHub reports a conflict with main, or a commit "
                      "names an open\n"
                      "  blocker or major as `Finding: sp-1234abcd` (prd_runner.py spillover add gives the id). A real\n"
                      "  major on this PR's own file goes into its order: issue_findings.py add <order> --source manual\n"
                      "  --review <the approved commit, 40 characters>, then set-disposition accepted, and the\n"
                      "  commit names it as `Finding: finding-4`.",
                      file=sys.stderr)
                continue
            ok, why = unanswered(root, slug, reviews, part[1], part[3])
            if why:
                print(f"open findings: {'' if ok else 'REFUSED. '}{why}", file=sys.stderr)
            if not ok:
                refused = True
        except Unknown as e:
            if from_judge:
                print(f"approved head: not checked, {e}", file=sys.stderr)
            else:
                print(f"open findings: not checked, {e}", file=sys.stderr)
    return 1 if refused else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Unknown as e:
        print(f"approved head: not checked, {e}", file=sys.stderr)
        sys.exit(0)

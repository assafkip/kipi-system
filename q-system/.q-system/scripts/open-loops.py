#!/usr/bin/env python3
"""Open-loops surfacer: nothing parked falls on the ground. (AUDHD anti-drop.)

Why this exists: deferred / half-baked / waiting-on-external items left as prose
in a ledger get forgotten. This reads the explicit registry
(q-system/memory/open-loops.json) plus any genuinely-deferred prd-os findings and
re-surfaces them at every SessionStart of a founder or non-fleet session via
additionalContext, so doing nothing keeps them in view instead of letting them rot.
The agent relays them to the founder. A fleet job (headless AND KIPI_AGENT set, see
run_type.py) gets nothing in hook mode (ASK-6020); `--report` is never cut.

Two modes:
  - hook mode (no args): unless a fleet job, emit {"hookSpecificOutput": {...additionalContext...}} for SessionStart.
  - `--report`:  print a plain checklist for a human to read on demand.

Discipline this enforces: a parked item is an entry in open-loops.json, never a
prose "deferred / your call later" line. Close a loop by setting status:"closed".

Fail-closed + never-blocks: any error -> emit nothing, exit 0. stdlib only.
"""
import glob
import json
import os
import re
import sys
from pathlib import Path

CAP = 25

# A deferred prd-os finding is a GENUINE open loop (not closeout bookkeeping) when
# its rationale points at real future work and is NOT "folded into" an issue.
FUTURE_WORK_RE = re.compile(r"\b(v2|v3|phase\s*2|phase\s*3|revisit|backlog|deferred to|once .+ exists|when .+ )", re.IGNORECASE)
FOLDED_RE = re.compile(r"folded into|refinement, not a standalone|confirmation, no defect", re.IGNORECASE)


def get_qroot(project_dir):
    nested = Path(project_dir) / "q-system" / "q-system" / "canonical"
    if nested.exists():
        return Path(project_dir) / "q-system" / "q-system"
    return Path(project_dir) / "q-system"


def project_root():
    pd = os.environ.get("CLAUDE_PROJECT_DIR")
    if pd:
        return Path(pd)
    # CLI fallback: this file is q-system/.q-system/scripts/open-loops.py
    return Path(__file__).resolve().parents[3]


def registry_loops(qroot):
    path = qroot / "memory" / "open-loops.json"
    try:
        data = json.loads(path.read_text())
    except Exception:
        return []
    out = []
    for loop in data.get("loops", []):
        if str(loop.get("status", "open")).lower() == "closed":
            continue
        title = (loop.get("title") or "").strip()
        action = (loop.get("next_action") or "").strip()
        if not title:
            continue
        out.append((title, action, bool(loop.get("needs_founder"))))
    return out


def ledger_root(repo_root):
    """Directory holding the ONE spillover ledger, shared by every worktree.

    Mirrors prd_runner.py `_ledger_root`: `.gitignore` excludes `*.jsonl`, so the
    ledger never travels through git and a per-worktree root gives each worktree a
    private copy. Resolving it any other way here would make this script blind to
    captures the gate can see -- the same load-path mistake as the marketplace clone.
    Fails open to repo_root (a missed skip only over-surfaces; it never drops).
    """
    import subprocess
    try:
        out = subprocess.run(["git", "rev-parse", "--git-common-dir"],
                             cwd=str(repo_root), capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            common = Path(out.stdout.strip())
            if not common.is_absolute():
                common = Path(repo_root) / common
            parent = common.resolve().parent
            if (parent / ".git").exists():
                return parent
    except Exception:
        pass
    return repo_root


def captured_finding_ids(repo_root):
    """Set of `defer-<prd-slug>-<finding-id>` ids the spillover ledger already holds.

    A `deferred` disposition AUTO-creates a spillover item (no-orphan-findings.md),
    and `gates run` stays RED until that item resolves. So a captured finding is
    TRACKED, not in limbo, whether its item is still open or already resolved --
    counting it in the catch-all below re-reported tracked work as untracked at
    every SessionStart (2026-08-14: 3 deterministic-reading findings nagged for
    weeks, 2 of them already RESOLVED). Reading is enough; this never writes.
    """
    ids = set()
    path = ledger_root(repo_root) / ".prd-os" / "spillover.jsonl"
    try:
        lines = path.read_text().splitlines()
    except Exception:
        return ids  # no ledger -> nothing is captured -> count everything (fail open)
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        rid = str(rec.get("id") or "")
        if rid.startswith("defer-"):
            ids.add(rid)
    return ids


def deferred_findings(repo_root):
    """Returns (surfaced, unclassified). surfaced = genuine future-work deferrals.
    unclassified = deferred + not closeout-bookkeeping + not keyword-matched + not
    already captured in the spillover ledger: COUNTED (never silently dropped) so a
    plainly-worded parked finding can't fall on the ground."""
    out = []
    seen = set()
    unclassified = 0
    captured = captured_finding_ids(repo_root)
    for jf in sorted(glob.glob(str(repo_root / ".prd-os" / "findings" / "*.jsonl"))):
        prd_slug = Path(jf).name[: -len("-findings.jsonl")] if jf.endswith("-findings.jsonl") else Path(jf).stem
        try:
            lines = Path(jf).read_text().splitlines()
        except Exception:
            continue
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if str(d.get("disposition", "")).lower() != "deferred":
                continue
            if f"defer-{prd_slug}-{d.get('id')}" in captured:
                continue  # the spillover ledger owns it; `gates run` is its enforcer
            rationale = (d.get("rationale") or "").strip()
            if not rationale or FOLDED_RE.search(rationale):
                continue  # closeout bookkeeping -> genuinely closed
            if FUTURE_WORK_RE.search(rationale):
                body = (d.get("body") or d.get("id") or "deferred item").strip()
                key = body[:60]
                if key in seen:
                    continue
                seen.add(key)
                out.append((body[:80], rationale[:120], False))
            else:
                unclassified += 1  # not auto-classified -> surfaced as a catch-all
    return out, unclassified


def collect(project_dir):
    repo = project_root()
    qroot = get_qroot(str(repo))  # anchor registry + findings to the same root (CLI-safe)
    loops = registry_loops(qroot)
    fnd, unclassified = deferred_findings(repo)
    loops += fnd
    return loops[:CAP], unclassified


def render(loops, unclassified=0):
    n = len(loops) + (1 if unclassified else 0)
    head = (f"# Open loops ({n}) -- surface these to the founder now. Nothing parked "
            f"falls on the ground.\n"
            f"# Close one: set status:\"closed\" in q-system/memory/open-loops.json.\n")
    lines = [head]
    for title, action, needs_founder in loops:
        tag = " [needs you]" if needs_founder else ""
        lines.append(f"- [ ] {title}{tag} -> {action}")
    if unclassified:
        lines.append(f"- [ ] {unclassified} deferred prd-os finding(s) not auto-classified "
                     f"-> review rationale in .prd-os/findings/ and either close (won't-do) or "
                     f"add to open-loops.json (so nothing stays in limbo)")
    return "\n".join(lines)


def _fleet_job_skips(hook):
    """run_type.skip_injection by path; False (inject as before) when it is absent."""
    try:
        import importlib.util
        lib = Path(__file__).resolve().parent / "run_type.py"
        spec = importlib.util.spec_from_file_location("run_type", lib)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.skip_injection(hook)
    except Exception as exc:
        # The hook wires 2>/dev/null, so stderr alone is invisible: a lagging instance
        # reverted the whole cut with no record (PR #953 review). One line in a file.
        msg = f"open-loops: run_type unavailable, fleet-job cut OFF: {exc!r}"
        sys.stderr.write(msg + "\n")
        # Fleet-shaped env only (run_type's predicate inlined, since run_type is what
        # is missing): a non-fleet session was never cut, so it has nothing to record
        # (round-3 review). ~/.config/kipi, like every other KIPI_STATE_DIR reader.
        fleet = ((os.environ.get("KIPI_AGENT") or "").strip()
                 and (os.environ.get("CLAUDE_CODE_ENTRYPOINT") or "").strip().startswith("sdk"))
        try:
            if not fleet:
                return False
            d = Path(os.environ.get("KIPI_STATE_DIR") or Path.home() / ".config" / "kipi")
            d.mkdir(parents=True, exist_ok=True)
            # State dir, not $TMPDIR: the PR reviewer deletes its TMPDIR at run end.
            # O_NOFOLLOW: a planted symlink is refused, not followed.
            fd = os.open(d / "run-type-failopen.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
            with os.fdopen(fd, "a") as fh:
                fh.write(msg + "\n")
        except Exception:
            pass
        return False


def main():
    try:
        project_dir = os.environ.get("CLAUDE_PROJECT_DIR", ".")
        report_mode = "--report" in sys.argv[1:]
        # Hook mode only (ASK-6020): "surface these to the founder" reached every
        # fleet worker run, 2.3k chars and 81 KB at p90, and a worker never talks
        # to him. --report stays: the heartbeat job runs it on purpose.
        if not report_mode and _fleet_job_skips("open-loops"):
            sys.exit(0)
        loops, unclassified = collect(project_dir)
        if not loops and not unclassified:
            if report_mode:
                print("No open loops. Clean.")
            sys.exit(0)
        body = render(loops, unclassified)
        if report_mode:
            print(body)
        else:
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "SessionStart", "additionalContext": body}}))
        sys.exit(0)
    except Exception:
        sys.exit(0)  # never block session start


if __name__ == "__main__":
    main()

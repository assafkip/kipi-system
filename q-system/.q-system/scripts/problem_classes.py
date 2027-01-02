#!/usr/bin/env python3
"""Problem classes: count fixes per PROBLEM, and stop the third patch (ASK-7785).

Rule-ID: RULE-2026-12-22-CORE

WHY. Founder, 2026-12-22: "if ... an issue keeps coming back and we keep doing patches,
that after we do that 3 times, the work needs to stop and do a root cause analysis of
what's causing these multiple patches, because we don't do patches, we fix things at the
core." Every older counter is keyed by one PR, one ticket or one hour (cap-ladder.py,
env-failure-lib.sh, review-rounds.py), so a problem that comes back under a new ticket
starts again at zero. review-outcome-watch.py saw 82 re-fixes in a week and was silenced,
because it could not tell a returning problem from planned multi-part work.

LEDGER  q-system/.q-system/problem-classes.json, tracked: per class the symptom as the
        logs print it, the one question, the fixes, the RCA. Edited by PR only.
STATE   <KIPI_STATE_DIR>/problem-classes/state.json: merged fixes and symptom times read
        from GitHub and the logs. `refresh` is its only writer.

A FIX COUNTS as a new patch only when the symptom was printed again AFTER the fix before
it merged and deployed (DEPLOY_LAG). Fixes with no return between them are one round. That
is what keeps a planned multi-part ticket quiet: its parts land with no symptom between.

STATES, computed, never typed in:
  open            fewer than MAX_PATCHES-1 rounds, the symptom still prints
  fixed-watching  the last fix is deployed and the symptom has not printed since
  closed          fixed-watching for CLOSE_DAYS: the live number closed it, not a merge
  rca-required    MAX_PATCHES-1 rounds, and the symptom printed again: no third patch
  rca-done        an RCA of the class passes rca-lint and names the whole fix; the count
                  starts again after its date, so a wrong RCA is caught the same way
A class with no log signature has no live reader. It is listed as such and never stops
anything: a stop needs evidence that the symptom returned.

Exit: 0 ok or allowed; 1 refused (commit-msg, stop) or a source could not be read.
"""
from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import json
import os
import re
import subprocess
import sys
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
LEDGER = HERE.parent / "problem-classes.json"
RCA_LINT = REPO / "plugins/kipi-core/skills/rca/scripts/rca-lint.py"

# The one number (founder, 2026-12-22, words above): the third patch does not start.
MAX_PATCHES = 3
# A merged fix runs after the pinned checkout's next tick plus the run already in memory.
DEPLOY_LAG = timedelta(hours=1)
CLOSE_DAYS = timedelta(days=7)
LOOKBACK = timedelta(days=21)  # how far back `refresh` reads PRs and logs
PLACE_MIN = 3                  # one title hit, or three weaker ones
REPOS = {"kipi-system": "assafkip/kipi-system", "chief": "assafkip/chief",
         "ASK_AI_consultant": "assafkip/ASK_AI_consultant"}
TS_RE = re.compile(r"(20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)?")
ASK_RE = re.compile(r"(?<![A-Za-z0-9])ASK-(\d+)", re.I)
# An order id, whole. 2026-12-29 (PR #1907): an entry written for one message named the ticket
# ASK-3829, which carries a whole program, and switched C11 off for every later commit of it.
ORDER_RE = re.compile(r"(?<![A-Za-z0-9])ASK-\d+-[^/\s]+", re.I)
# The worker's own PR titles say who typed the code, never what it fixes.
BOILERPLATE_RE = re.compile(r"^.*committed by the worker", re.I)
# An RCA states these two lines; a class seeded before this file carries them in the ledger.
CLASS_LINE_RE = re.compile(r"^[\s>*-]*Problem-class:\**\s*(C\d+)\b", re.M)
WHOLE_FIX_RE = re.compile(r"^[\s>*-]*Whole fix:\**[ \t]*\S.{19,}", re.M)
PR_CITE_RE = re.compile(r"(?:#|\bPR\s+|/pull/)(\d{2,6})\b")
RCA_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\.md$")
# Work that is not a patch: writing the RCA, or correcting the ledger itself.
NOT_A_PATCH = ("q-system/output/rca/*", "q-system/output/plans/*", "q-system/.q-system/problem-classes.json")


class SourceError(Exception):
    pass


def parse_ts(s: str) -> datetime:
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def home() -> Path:
    return Path(os.environ.get("KIPI_CLASS_HOME") or Path.home())


def state_path() -> Path:
    base = Path(os.environ.get("KIPI_STATE_DIR") or home() / ".local/state/kipi")
    return base / "problem-classes/state.json"


def rca_dirs() -> list[Path]:
    # RCAs are written in the shared checkout and most are never committed (the same root
    # com.kipi.review-outcome-watch reads), so the running tree alone would miss them.
    return [REPO / "q-system/output/rca", home() / "projects/kipi-system/q-system/output/rca"]


def load_ledger(path: Path | None = None) -> list[dict]:
    try:
        return json.loads((path or LEDGER).read_text())["classes"]
    except (OSError, ValueError, KeyError) as exc:
        raise SourceError(f"ledger {path or LEDGER}: {exc}")


def load_state(path: Path | None = None) -> dict | None:
    """None when it was never written: "not measured" is never "nothing seen"."""
    try:
        return json.loads((path or state_path()).read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise SourceError(f"state: {exc}")


# ---- matching ----------------------------------------------------------------

def _work_ids(title: str, tickets: list[str]) -> set[str]:
    """Tickets from the title and from `tickets` (ids or branch names); an order id only from
    `tickets`: a message can cite another order, the branch says whose work it is."""
    ids = {f"ASK-{n}" for text in (title, *tickets) for n in ASK_RE.findall(text or "")}
    return ids | {o.upper() for t in tickets for o in ORDER_RE.findall(t or "")}


def place(classes: list[dict], title: str = "", body: str = "", files: list[str] = (),
          tickets: list[str] = ()) -> dict:
    """Which class a piece of work belongs to: {"cls": id or None, "why", "scores"}.

    Deterministic: the class's own words in the title weigh 3, its words or its printed
    symptom in the body 1 each (2 at most), one of its files 1, a ticket already on exactly
    one class 2. Under PLACE_MIN, or a tie, is UNPLACED and said so, never guessed."""
    title = BOILERPLATE_RE.sub("", title or "")
    ids = _work_ids(title, tickets)
    body = (body or "")[:4000]
    owners: dict[str, set[str]] = {}
    for c in classes:
        for t in c["match"].get("tickets", []):
            owners.setdefault(t, set()).add(c["id"])
    scores: dict[str, int] = {}
    for c in classes:
        m = c["match"]
        if ids & {t.upper() for t in m.get("not_tickets", {})}:
            continue
        words = [re.compile(w, re.I) for w in m.get("words", [])]
        printed = [re.compile(s["re"]) for s in c["symptom"]]
        n = 3 if any(w.search(title) for w in words) else 0
        n += min(2, sum(1 for w in words + printed if w.search(body)))
        if n and any(fnmatch.fnmatch(f, g) for f in files for g in m.get("files", [])):
            n += 1  # a shared file alone names no problem: linear-worker.sh is in ten classes
        if any(owners.get(t) == {c["id"]} for t in ids):
            n += 2
        if n:
            scores[c["id"]] = n
    top = sorted(scores.items(), key=lambda kv: -kv[1])
    if not top or top[0][1] < PLACE_MIN:
        return {"cls": None, "why": "no class's words or symptom matched strongly enough", "scores": scores}
    if len(top) > 1 and top[1][1] == top[0][1]:
        return {"cls": None, "why": f"tie: {top[0][0]} and {top[1][0]}", "scores": scores}
    return {"cls": top[0][0], "why": f"score {top[0][1]}", "scores": scores}


# ---- counting ----------------------------------------------------------------

def printed_between(seen: list[datetime], after: datetime, until: datetime) -> datetime | None:
    i = bisect_right(seen, after)
    return seen[i] if i < len(seen) and seen[i] <= until else None


def rounds(fixes: list[dict], seen: list[datetime], after: datetime | None = None) -> list[list[dict]]:
    """Fixes grouped into patches. A new one starts only when the symptom printed again
    between the last fix's deploy and this fix's merge; anything else is the same patch."""
    out: list[list[dict]] = []
    for f in sorted(fixes, key=lambda x: x["at"]):
        if after and f["at"] <= after:
            continue
        if out and not printed_between(seen, out[-1][-1]["at"] + DEPLOY_LAG, f["at"]):
            out[-1].append(f)
        else:
            out.append([f])
    return out


def _rca_lint():
    spec = importlib.util.spec_from_file_location("rca_lint", RCA_LINT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_rca(cls: dict, path: Path) -> str:
    """"" when this RCA lifts the stop, else the reason it does not."""
    try:
        text = path.read_text(errors="replace")
    except OSError as exc:
        return f"cannot be read ({exc.strerror})"
    lint = _rca_lint()
    if lint.SKIP_MARKER in text:  # the marker makes the lint pass on anything
        return "carries the rca-lint skip marker"
    bad = lint.lint_file(str(path))
    if bad:
        return f"rca-lint refuses it ({len(bad)} violation(s))"
    linked = path.name == Path((cls.get("rca") or {}).get("file") or "-").name
    if not (WHOLE_FIX_RE.search(text) or (linked and cls["rca"].get("whole_fix"))):
        return "names no whole fix (a line `Whole fix: <what ends the class>`)"
    return ""


def class_rca(cls: dict, now: datetime, dirs: list[Path] | None = None) -> dict | None:
    """The newest valid RCA of the class dated on or before now, with why others failed."""
    want = Path((cls.get("rca") or {}).get("file") or "-").name
    best, refused = None, []
    for d in dirs if dirs is not None else rca_dirs():
        for p in sorted(d.glob("*.md")) if d.is_dir() else []:
            m = RCA_DATE_RE.search(p.name)
            if not m:
                continue
            # The filename date is Pacific; the day ends at 08:00 UTC. A fix merged the same
            # day is the work the RCA describes, so the count starts after the day.
            day_end = parse_ts(m.group(1) + "T08:00:00Z") + timedelta(days=1)
            if day_end - timedelta(days=1) > now:
                continue
            if p.name != want and cls["id"] not in CLASS_LINE_RE.findall(p.read_text(errors="replace")):
                continue
            why = check_rca(cls, p)
            if why:
                refused.append(f"{p.name}: {why}")
            elif not best or day_end > best["after"]:
                best = {"path": str(p), "after": day_end}
    return best or ({"path": None, "after": None, "refused": refused} if refused else None)


def judge(cls: dict, fixes: list[dict], seen: list[datetime], now: datetime, rca: dict | None = None) -> dict:
    fixes = [f for f in fixes if f["at"] <= now]
    seen = sorted(s for s in seen if s <= now)
    good = rca if rca and rca.get("path") else None
    rds = rounds(fixes, seen, good["after"] if good else None)
    out = {"id": cls["id"], "rounds": len(rds), "fixes": len(fixes), "rca": good and good["path"],
           "rca_refused": (rca or {}).get("refused", []), "reader": bool(cls["symptom"]),
           "last_seen": iso(seen[-1]) if seen else None,
           "seen_7d": sum(1 for s in seen if s > now - timedelta(days=7)),
           "counted": [[f["pr"] for f in r] for r in rds], "since": None}
    if not rds:
        out["state"] = "rca-done" if good else "open"
        return out
    live = rds[-1][-1]["at"] + DEPLOY_LAG
    back = printed_between(seen, live, now)
    if not back:
        quiet = out["reader"] and now - live >= CLOSE_DAYS
        out["state"] = "closed" if quiet else "fixed-watching"
    elif len(rds) >= MAX_PATCHES - 1:
        out["state"], out["since"] = "rca-required", iso(back)
    else:
        out["state"] = "rca-done" if good else "open"
    return out


def merged_fixes(cls: dict, state: dict | None) -> list[dict]:
    """Ledger fixes plus the merged PRs `refresh` placed in the class, one row per PR."""
    rows = {f["pr"]: f["at"] for f in cls.get("fixes", [])}
    for f in (state or {}).get("fixes", {}).get(cls["id"], []):
        rows.setdefault(f["pr"], f["at"])
    return [{"pr": k, "at": parse_ts(v)} for k, v in rows.items()]


def judge_all(classes: list[dict], state: dict, now: datetime, dirs: list[Path] | None = None) -> dict[str, dict]:
    out = {}
    lost = {m.split(": ")[0] for m in state.get("missing_logs", [])}
    for c in classes:
        seen = [parse_ts(s) for s in state.get("seen", {}).get(c["id"], [])]
        # A log this refresh could not read proves no quiet days, so it cannot close a class.
        r = judge({**c, "symptom": [s for s in c["symptom"] if s["log"] not in lost]}, merged_fixes(c, state), seen, now, class_rca(c, now, dirs))
        r["held_since"] = (state.get("held") or {}).get(c["id"]) or r["since"]
        out[c["id"]] = r
    return out


# ---- the stop ----------------------------------------------------------------

def stop_answer(title: str = "", body: str = "", files: list[str] = (), tickets: list[str] = (),
                started: datetime | None = None, now: datetime | None = None,
                classes: list[dict] | None = None, state: dict | None = None,
                dirs: list[Path] | None = None) -> dict:
    """The one answer every door asks before a patch starts (ASK-7785).

    {"stop": bool, "cls", "why"}. stop is True only when the work is placed in a class in
    rca-required, it is not the RCA itself, and it did not start before the class was held.
    The worker's next_actor turns stop into "rca|RCA first: ..."; the commit-msg hook turns
    it into a refusal. It reads; it writes nothing."""
    now = now or datetime.now(timezone.utc)
    classes = classes if classes is not None else load_ledger()
    state = state if state is not None else load_state()
    if state is None:
        return {"stop": False, "cls": None, "why": "NOT CHECKED: no class state yet (problem_classes.py refresh writes it)"}
    if files and all(any(fnmatch.fnmatch(f, g) for g in NOT_A_PATCH) for f in files):
        return {"stop": False, "cls": None, "why": "an RCA, a plan or the ledger, not a patch"}
    if title.startswith("Revert "):
        return {"stop": False, "cls": None, "why": "a revert removes a change; it adds no patch"}
    hit = place(classes, title, body, files, tickets)
    if not hit["cls"]:
        return {"stop": False, "cls": None, "why": f"unplaced: {hit['why']}"}
    cls = next(c for c in classes if c["id"] == hit["cls"])
    r = judge_all([cls], state, now, dirs)[cls["id"]]
    if r["state"] != "rca-required":
        return {"stop": False, "cls": cls["id"], "why": f"{cls['id']} is {r['state']}"}
    if started and started <= parse_ts(r["held_since"]):
        return {"stop": False, "cls": cls["id"], "why": f"{cls['id']} was held at {r['held_since']}, after this work started"}
    refused = "; ".join(r["rca_refused"])
    return {"stop": True, "cls": cls["id"], "why": (
        f"RCA first: {cls['id']} ({cls['name']}) has {r['rounds']} patches and came back at {r['since']}. "
        f"A patch number {MAX_PATCHES} does not start (founder, 2026-12-22). Question to answer: {cls['question']} "
        f"Packet: python3 q-system/.q-system/scripts/problem_classes.py packet {cls['id']}"
        + (f" RCA not accepted: {refused}" if refused else ""))}


# ---- sources -----------------------------------------------------------------

def read_seen(classes: list[dict], since: datetime) -> tuple[dict[str, list[str]], list[str]]:
    """{class: [times its symptom printed]}, one per hour, and the logs that could not be read."""
    by_log: dict[str, list[tuple[str, re.Pattern, bool]]] = {}
    for c in classes:
        for s in c["symptom"]:
            by_log.setdefault(s["log"], []).append((c["id"], re.compile(s["re"]), bool(s.get("carry"))))
    seen: dict[str, dict[str, str]] = {c["id"]: {} for c in classes}
    missing = []
    for log, pats in by_log.items():
        path = home() / log
        last = None
        try:
            fh = open(path, errors="replace")
        except OSError as exc:
            missing.append(f"{log}: {exc.strerror}")
            continue
        with fh:
            for line in fh:
                # Only the head of a line is its stamp. The worker log also holds diffs and
                # model output that QUOTE these lines, unstamped: they are not the symptom.
                m = TS_RE.search(line, 0, 90)
                if m:
                    last = m.group(1) + (m.group(2) or "Z")
                for cid, rx, carry in pats:
                    if (m or carry) and last and rx.search(line):
                        t = parse_ts(last)
                        if t >= since:
                            seen[cid].setdefault(iso(t)[:13], iso(t))
    return {k: sorted(v.values()) for k, v in seen.items()}, missing


def read_prs(since: datetime) -> list[dict]:
    out = []
    for name, slug in REPOS.items():
        r = subprocess.run(["gh", "pr", "list", "--repo", slug, "--state", "merged", "--base", "main", "--limit", "1000",
                            "--search", f"merged:>={since.date().isoformat()}",
                            "--json", "number,title,body,headRefName,mergedAt,files"], capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            raise SourceError(f"gh pr list {slug} rc={r.returncode}: {r.stderr.strip()[:200]}")
        rows = json.loads(r.stdout or "[]")
        if len(rows) >= 1000:  # a full page is a cut-off page: older fixes would vanish
            raise SourceError(f"gh pr list {slug} returned a full page; fixes truncated")
        out += [{**p, "repo": name, "files": [f["path"] for f in p.get("files") or []]} for p in rows]
    return out


def place_prs(classes: list[dict], prs: list[dict]) -> tuple[dict[str, list[dict]], list[str]]:
    fixes: dict[str, list[dict]] = {c["id"]: [] for c in classes}
    unplaced = []
    for p in sorted(prs, key=lambda x: x["mergedAt"]):
        ref = f"{p['repo']}#{p['number']}"
        hit = place(classes, p["title"], p.get("body") or "", p.get("files") or [],
                    [p.get("headRefName") or ""])
        if hit["cls"]:
            fixes[hit["cls"]].append({"pr": ref, "at": p["mergedAt"]})
        else:
            unplaced.append(ref)
    return fixes, unplaced


def carry_over(classes: list[dict], old: dict, since: datetime, seen: dict, fixes: dict) -> None:
    """Add what an earlier refresh saw and this one no longer can (PR #1485 r1).

    A log that is missing, rotated or older than LOOKBACK reads as "no symptom", which made
    two patches one and lifted a hold with no RCA. Evidence is only ever added. Two things
    reset it, both reviewed edits of the ledger: a changed symptom drops the old sightings,
    and a fix inside LOOKBACK is placed again from the current rules."""
    for c in classes:
        cid = c["id"]
        if (old.get("symptoms") or {}).get(cid) == c["symptom"]:
            by_hour = {t[:13]: t for t in (old.get("seen") or {}).get(cid, [])}
            seen[cid] = sorted({**by_hour, **{t[:13]: t for t in seen[cid]}}.values())
        have = {f["pr"] for f in fixes[cid]}  # the PR search is by day, `since` is to the second
        fixes[cid] = [f for f in (old.get("fixes") or {}).get(cid, [])
                      if parse_ts(f["at"]) < since and f["pr"] not in have] + fixes[cid]


def refresh(now: datetime | None = None) -> tuple[dict, dict[str, dict]]:
    now = now or datetime.now(timezone.utc)
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("KIPI_CLASS_HOME"):
        raise SourceError("refused: live refresh under pytest")
    classes = load_ledger()
    old = load_state() or {}
    since = now - LOOKBACK
    seen, missing = read_seen(classes, since)
    fixes, unplaced = place_prs(classes, read_prs(since))
    carry_over(classes, old, since, seen, fixes)
    state = {"at": iso(now), "symptoms": {c["id"]: c["symptom"] for c in classes}, "seen": seen, "fixes": fixes, "unplaced": unplaced, "missing_logs": missing,
             "held": old.get("held") or {}}
    judged = judge_all(classes, state, now)
    # `held` is when the stop was first SAID. Work that started before it finishes: the rule
    # stops a patch about to start, not one in review.
    state["held"] = {k: state["held"].get(k) or iso(now) for k, r in judged.items() if r["state"] == "rca-required"}
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"state.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, indent=1) + "\n")
    tmp.replace(path)
    return state, judged


def report(classes: list[dict], state: dict, judged: dict[str, dict]) -> str:
    n = sum(len(v) for v in state["fixes"].values())
    lines = [f"problem-classes {state['at']}: placed {n} of {n + len(state['unplaced'])} merged PRs in {LOOKBACK.days} days"]
    for c in classes:
        r = judged[c["id"]]
        tail = "" if r["reader"] else " NO LIVE READER: never stops, never closes"
        lines.append(f"  {c['id']} {r['state']} patches={r['rounds']} seen_7d={r['seen_7d']} last={r['last_seen']} {c['name']}{tail}")
        if r["state"] == "rca-required":
            lines.append(f"    RCA FIRST: {c['question']} Next: the next worker or session that starts on {c['id']} writes it.")
    lines += [f"  COULD NOT READ {m}" for m in state["missing_logs"]]
    return "\n".join(lines)


# ---- the packet --------------------------------------------------------------

def packet(cls: dict, state: dict, now: datetime) -> str:
    """What the RCA of a class starts from. cap-ladder's packet (fable-escalate.py
    collect_rca_sources) holds one ticket's diff and threads; this holds the class."""
    r = judge_all([cls], state, now)[cls["id"]]
    prefix = "https://github.com/assafkip/"
    rows = "\n".join(f"- patch {i}: " + ", ".join(f"{prefix}{p.replace('#', '/pull/')}" for p in g)
                     for i, g in enumerate(r["counted"], 1))
    nums = {f["pr"].split("#")[1] for f in merged_fixes(cls, state)}
    earlier: dict[str, str] = {}
    for d in rca_dirs():
        for p in sorted(d.glob("*.md")) if d.is_dir() else []:
            text = p.read_text(errors="replace")
            hit = place([cls], p.stem.replace("-", " "), text)
            # An RCA names its class's fixes more reliably than its words. Two, because a
            # bare number names no repo (review-outcome-watch.py rca_cites has the same limit).
            if hit["cls"] or (hit["scores"] and len(nums & set(PR_CITE_RE.findall(text))) >= 2):
                earlier.setdefault(p.name, str(p))
    return f"""# RCA packet: {cls['id']} {cls['name']}

State: {r['state']}, {r['rounds']} patches, {r['fixes']} fix PRs, symptom last printed {r['last_seen']}.
The question no earlier fix asked: {cls['question']}

## Every fix so far, grouped by patch (the symptom printed again between patches)
{rows or '- none recorded'}

## The symptom, as the logs print it
{chr(10).join('- ~/' + s['log'] + ' matching `' + s['re'] + '`' for s in cls['symptom']) or '- no log signature'}

## Earlier RCAs that match this class. Say why each did not end it.
{chr(10).join('- ' + e for e in earlier.values()) or '- none found'}

## Before proposing any code: is the whole fix already built?
Open the files the fixes above touched, on origin/main, and search for the answer to the question
under other names. State the search and its result in the RCA, with a control term that does match.

## What lifts the stop
A file q-system/output/rca/rca-<slug>-<YYYY-MM-DD>.md that passes
plugins/kipi-core/skills/rca/scripts/rca-lint.py and carries these two lines:
Problem-class: {cls['id']}
Whole fix: <the one change that ends the class, and the live number that proves it>

Live number: python3 q-system/.q-system/scripts/problem_classes.py number {cls['id']} (now {r['seen_7d']}, must reach {cls.get('target', 0)})
"""


# ---- doors and CLI -----------------------------------------------------------

def _git(*args: str) -> str:
    r = subprocess.run(["git", *args], capture_output=True, text=True, timeout=20)
    return r.stdout.strip() if r.returncode == 0 else ""


def commit_msg(msg_file: str) -> int:
    """The commit-msg hook: every commit in this repo passes it, a session's included."""
    top = _git("rev-parse", "--show-toplevel")
    # A worker's build was asked at the pick, before it was paid for. Refusing its commit
    # here would stash a paid build, which is class C02.
    if "/.config/kipi/worktrees/" in top + "/":
        return 0
    if _git("rev-parse", "-q", "--verify", "MERGE_HEAD"):
        return 0
    try:
        text = "\n".join(l for l in Path(msg_file).read_text(errors="replace").splitlines() if not l.startswith("#"))
        title, _, body = text.strip().partition("\n")
        first = _git("log", "--format=%cI", "--reverse", "origin/main..HEAD").splitlines()
        branch = _git("symbolic-ref", "--short", "-q", "HEAD")
        ans = stop_answer(title, body, _git("diff", "--cached", "--name-only").splitlines(),
                          [branch] if branch else [],
                          parse_ts(first[0]) if first else None)
    except (SourceError, OSError, ValueError) as exc:
        # Said, not refused: a gate that cannot measure must not lock the repo (class C12).
        print(f"problem-class: NOT CHECKED: {exc}", file=sys.stderr)
        return 0
    if not ans["stop"]:
        return 0
    print(f"problem-class: {ans['why']}\n  Wrong class? Add the order id of this branch to match.not_tickets of {ans['cls']} in "
          f"q-system/.q-system/problem-classes.json with the reason; the ticket id only when no order of it can be this class. "
          "The reviewer reads it.", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("refresh", help="read PRs and logs, write the state, print every class")
    p.add_argument("--if-older-min", type=int, default=0)
    sub.add_parser("status", help="print every class from the last refresh")
    for name in ("packet", "number"):
        sub.add_parser(name).add_argument("cls")
    p = sub.add_parser("stop", help="exit 1 when this work would be a third patch; reads the body on stdin")
    p.add_argument("--title", default="")
    p.add_argument("--ticket", action="append", default=[])
    p.add_argument("--file", action="append", default=[])
    p.add_argument("--started", default="")
    p = sub.add_parser("commit-msg")
    p.add_argument("message_file")
    a = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    if a.cmd == "commit-msg":
        return commit_msg(a.message_file)
    try:
        if a.cmd == "refresh":
            old = load_state()
            if old and a.if_older_min and now - parse_ts(old["at"]) < timedelta(minutes=a.if_older_min):
                return 0
            state, judged = refresh(now)
            print(report(load_ledger(), state, judged))
            return 1 if state["missing_logs"] else 0
        if a.cmd == "stop":
            body = "" if sys.stdin.isatty() else sys.stdin.read()
            ans = stop_answer(a.title, body, a.file, a.ticket, parse_ts(a.started) if a.started else None, now)
            print(json.dumps(ans))
            return 1 if ans["stop"] else 0
        classes, state = load_ledger(), load_state()
        if state is None:
            raise SourceError("no state yet; run refresh")
        if a.cmd == "status":
            print(report(classes, state, judge_all(classes, state, now)))
            return 0
        cls = next((c for c in classes if c["id"] == a.cls.upper()), None)
        if cls is None:
            raise SourceError(f"no class {a.cls}")
        if a.cmd == "packet":
            print(packet(cls, state, now))
        else:
            r = judge_all([cls], state, now)[cls["id"]]
            print(r["seen_7d"] if r["reader"] else "no live reader")
        return 0
    except (SourceError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"problem-classes: COULD NOT READ, nothing judged: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

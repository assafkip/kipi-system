#!/usr/bin/env python3
"""ASK-6627 Part 2: stop a duplicate ticket at filing time, as a lead behind evidence.

One chokepoint. alert-to-linear.py is the only code that creates a ticket for BOTH
the alert path and the spillover path (`prd_runner.py spillover add` reaches Linear
through spillover-linear-check.file_record -> _file_ticket -> alert-to-linear.py),
so the check lives here and is called from there once.

Two stages, and the order is the point:
  1. DETERMINISTIC candidates only: the same file, the same PR, an ASK or sp- id
     mention, or title overlap. No model picks which pairs exist.
  2. Jev (pinned jev-1.13.0) judges ONLY those pairs, one yes/no question each.
A "duplicate" at or above THRESHOLD folds the new finding into the existing ticket
as a comment. Anything else, and EVERY error, files a new ticket as before.

Why fail open: a broken classifier must never drop a real finding. find_duplicate
catches everything and answers None. It prints the failure to stderr so a 422 or an
empty answer is loud (jev-evaluation-2026-09-21.md section 6: the 2026-09-20 run got
HTTP 422 on all 61 calls and printed clean empty results at exit 0), but it never
blocks a filing.

Why THRESHOLD is measured and not chosen: the cut is where precision on the
known-duplicate verdicts reaches 90%, with recall printed beside it (RULE-2026-09-19-A:
Jev ordering works, its cut points fail). On 2026-12-08 no cut reached it, so the
shipped value is None (off) and the wiring waits for a measured number.

The HTTP client is the one from jev_backlog_rank.py (same endpoint, same pin, same
401/422-fail-loud rule), kept in a few lines here because that module is declared
inert and a hot filing path must not import 887 lines of ranker.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-1.13.0"                     # pinned; jev-latest changes silently
MAX_PAIRS = 5                            # Jev judges at most this many pairs per filing
STATE_CHARS = 1500
# Wall-clock budget for the whole Jev step of one filing. The check runs inside the
# fingerprint lock, so a slow vendor must cost bounded seconds, not 15 attempts x 30 s
# (PR #1052 review: 485 s against a 180 s lock wait and a 120 s filer cap).
BUDGET_SECONDS = 25
CALL_TIMEOUT_SECONDS = 8
TITLE_OVERLAP_MIN = 0.5                  # Jaccard of title word sets
TITLE_WORDS_MIN = 3                      # a shorter title cannot overlap by accident
# OFF. None means find_duplicate asks Jev nothing and files as before. Measured 2026-12-08
# (THRESHOLD_EVIDENCE): across 7,812 deterministic pairs, no P(yes) cut reaches 90%
# precision on the known-duplicate verdicts (best: 0.97 flags 5 pairs, 1 known). Jev says
# "same topic" for sibling findings of one PR review. Turning this on means putting a
# measured number here and re-running the measurement, not choosing one.
THRESHOLD = None
THRESHOLD_EVIDENCE = "q-system/output/plans/dup-at-filing-threshold-2026-12-08.md"

QUESTION = {"type": "noul", "instructions": {"question":
            "Do these two engineering tickets report the same underlying problem, "
            "so that fixing one would fix the other?"}}

_PATH = re.compile(r"(?<![\w/.-])((?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*\."
                   r"(?:py|sh|md|json|ts|js|yml|yaml|jsonl|toml|html|plist|mjs|tsx))\b")
_PR = re.compile(r"(?:#|\bPR ?|/pull/)(\d{2,5})\b")
_ID = re.compile(r"\b(ASK-\d+|sp-[0-9a-f]{8})\b")
_FROM = re.compile(r"\bfrom ASK-\d+")
_WORD = re.compile(r"[a-z][a-z0-9_-]{3,}")
_STOP = frozenset("this that with from have been were will when what which into than then them they does not "
                  "ticket issue alert failed error file files kipi system".split())


def signals(title: str, desc: str = "") -> dict:
    """The deterministic fingerprint of a ticket: paths (basenames), PRs, ids, title words."""
    text = f"{title}\n{desc}"
    # "from ASK-n" is a spillover row naming the ticket that PRODUCED it. It is not a
    # claim of sameness, and without this the source ticket ranks first for every row.
    ids_text = _FROM.sub("", text)
    return {
        "paths": {m.rsplit("/", 1)[-1].lower() for m in _PATH.findall(text)},
        "prs": set(_PR.findall(text)),
        "ids": set(_ID.findall(ids_text)),
        "words": {w for w in _WORD.findall((title or "").lower()) if w not in _STOP},
    }


def shared(a: dict, b: dict, a_ident: str = "", b_ident: str = "") -> list:
    """Which deterministic signals two tickets share. Empty list = not a candidate pair."""
    why = []
    # An id mention counts when either ticket names the other, or both name the same third one.
    if (b_ident and b_ident in a["ids"]) or (a_ident and a_ident in b["ids"]) or (a["ids"] & b["ids"]):
        why.append("id")
    if a["prs"] & b["prs"]:
        why.append("pr")
    if a["paths"] & b["paths"]:
        why.append("path")
    if len(a["words"]) >= TITLE_WORDS_MIN and len(b["words"]) >= TITLE_WORDS_MIN:
        if len(a["words"] & b["words"]) / len(a["words"] | b["words"]) >= TITLE_OVERLAP_MIN:
            why.append("title")
    return why


# Strongest evidence first: an explicit id beats a shared PR beats a shared path beats title words.
_RANK = {"id": 8, "pr": 4, "path": 2, "title": 1}


def candidate_pairs(new: dict, pool: list, max_pairs: int = MAX_PAIRS) -> list:
    """(candidate, why) for the pool tickets that share a deterministic signal, best first.

    `new` and each pool row: {"identifier", "title", "description"}. A ticket is never
    its own candidate. Capped at max_pairs so one filing cannot fan out into a bill.
    """
    ns = signals(new.get("title", ""), new.get("description", ""))
    out = []
    for c in pool:
        if c.get("identifier") and c.get("identifier") == new.get("identifier"):
            continue
        why = shared(ns, signals(c.get("title", ""), c.get("description", "")),
                     new.get("identifier", ""), c.get("identifier", ""))
        if why:
            out.append((sum(_RANK[w] for w in why), c, why))
    out.sort(key=lambda t: (-t[0], str(t[1].get("identifier"))))
    return [(c, why) for _, c, why in out[:max_pairs]]


def _key() -> str:
    k = os.environ.get("TYPESAFE_API_KEY")
    if k:
        return k.strip()
    p = Path.home() / ".config/kipi/typesafe.key"
    if not p.exists():
        raise RuntimeError("no TYPESAFE_API_KEY and no ~/.config/kipi/typesafe.key")
    return p.read_text().strip()


def _state(new: dict, cand: dict) -> dict:
    def one(t):
        return {"title": t.get("title", ""), "description": (t.get("description") or "")[:STATE_CHARS]}
    return {"new_ticket": one(new), "existing_ticket": one(cand)}


def post_pair(new: dict, cand: dict, key: str) -> dict:
    """One Jev call. Returns the response or raises. A 401, 422 or empty answer RAISES (loud)."""
    body = json.dumps({"state": _state(new, cand), "model": MODEL,
                       "questions": {"dup": QUESTION}}).encode()
    # ONE attempt, no backoff: the whole step has a wall-clock budget, and a failed
    # pair simply files as before. A retry loop here is what made the ceiling 485 s.
    try:
        req = urllib.request.Request(
            API, data=body, headers={"Authorization": f"Bearer {key}",
                                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=CALL_TIMEOUT_SECONDS) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} {e.read()[:300]!r}")   # 401/422 fail loud
    except Exception as e:                           # noqa: BLE001
        raise RuntimeError(str(e) or "no response")


def p_duplicate(resp: dict) -> float:
    """P(yes) from a response. Raises on an empty or malformed answer: empty is never 'no'."""
    v = (((resp or {}).get("answers") or {}).get("dup") or {}).get("noul")
    if v is None:
        raise RuntimeError(f"empty Jev answer: {str(resp)[:200]}")
    return float(v)


def judge_pair(new: dict, cand: dict, post=None) -> float:
    post = post or (lambda n, c: post_pair(n, c, _key()))
    return p_duplicate(post(new, cand))


_DEFAULT = object()


def extra_lock_seconds() -> int:
    """Worst-case seconds the check can hold a lock or a filer subprocess: 0 while it is off.

    Callers add this to their waits so a wait still outlasts the longest holder, without
    charging every alert for a step that cannot run (PR #1052 review, round 2: the
    constants were doubled for everyone while THRESHOLD is None).
    """
    if THRESHOLD is None:
        return 0
    return 5 * 30 + BUDGET_SECONDS + CALL_TIMEOUT_SECONDS   # 5 Linear calls at 30 s + the Jev step


def find_duplicate(new: dict, pool: list, judge=None, threshold=_DEFAULT, budget=BUDGET_SECONDS):
    """The existing ticket this finding duplicates, or None. NEVER raises.

    Returns {"identifier", "p", "why"} for the best pair at or above threshold. A
    judge error on one pair skips that pair; a failure of the whole step returns None.
    Both print to stderr. Either way the caller files as it did before.
    """
    # Read THRESHOLD at call time, not at def time: a default argument binds once, and
    # a later change to the module constant would silently not apply.
    if threshold is _DEFAULT:
        threshold = THRESHOLD
    if threshold is None:
        return None
    judge = judge or judge_pair
    try:
        best = None
        started = time.monotonic()
        for cand, why in candidate_pairs(new, pool):
            if time.monotonic() - started > budget:
                sys.stderr.write("dup-at-filing: time budget spent; filing as usual\n")
                break
            try:
                p = judge(new, cand)
            except Exception as exc:               # noqa: BLE001
                sys.stderr.write(f"dup-at-filing: Jev failed on {cand.get('identifier')}: {exc!r}; filing as usual\n")
                continue
            if p >= threshold and (best is None or p > best["p"]):
                best = {"identifier": cand.get("identifier"), "id": cand.get("id"), "p": p, "why": why}
        return best
    except Exception as exc:                       # noqa: BLE001
        sys.stderr.write(f"dup-at-filing: check failed: {exc!r}; filing as usual\n")
        return None


# --------------------------------------------------------------------------- #
# the candidate pool: open tickets that could be the same problem
# --------------------------------------------------------------------------- #
_OPEN = '{team:{key:{eq:"%s"}},state:{type:{nin:["completed","canceled"]}}%s}'
_FIELDS = "nodes{id identifier title description project{id}}"


def pool_queries(new: dict, team_key: str) -> list:
    """GraphQL (query, variables) pairs. Bounded: at most two calls per filing.

    A: open tickets whose title or description contains a path basename, a PR number
       or an id the new ticket names (server side, so the board is never paged).
    B: the 50 most recently updated open tickets, for the title-overlap signal.
    """
    ns = signals(new.get("title", ""), new.get("description", ""))
    toks = sorted(ns["paths"])[:4] + sorted(f"#{p}" for p in ns["prs"])[:3] + sorted(ns["ids"])[:3]
    qs = []
    if toks:
        ors = ",".join('{title:{containsIgnoreCase:"%s"}},{description:{containsIgnoreCase:"%s"}}'
                       % (t.replace('"', ""), t.replace('"', "")) for t in toks)
        extra = ",or:[%s]" % ors
        qs.append("query{issues(filter:%s,first:30){%s}}" % (_OPEN % (team_key, extra), _FIELDS))
    qs.append("query{issues(filter:%s,first:50,orderBy:updatedAt){%s}}" % (_OPEN % (team_key, ""), _FIELDS))
    return qs


def fetch_pool(ln, new: dict, team_key: str, project_id=_DEFAULT) -> list:
    """The deduplicated candidate pool. Raises on a Linear failure; the caller fails open.

    project_id: the project the create path would route the new ticket to. A fold must
    not attach a finding to another repo's project, so candidates are kept only from the
    same project (None means "no project", and matches only project-less tickets).
    """
    seen, out = set(), []
    for q in pool_queries(new, team_key):
        for n in ((ln.graphql(q, {}) or {}).get("issues") or {}).get("nodes") or []:
            if n["identifier"] in seen:
                continue
            if project_id is not _DEFAULT and ((n.get("project") or {}).get("id")) != project_id:
                continue
            seen.add(n["identifier"])
            out.append(n)
    return out

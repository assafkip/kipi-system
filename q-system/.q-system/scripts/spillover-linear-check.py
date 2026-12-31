#!/usr/bin/env python3
"""Spillover -> Linear: file each new ledger row once, and say so when one is not.

ASK-1552. Founder, 2026-09-12, verbatim: "Backlog where? In linear or is it
going to disappear" and then "You told me you saved this exact thing to memory
many times. Is not true." Measured by script that day: `.prd-os/spillover.jsonl`
is untracked in git in chief, consulting and kipi-system, and nothing carried it
to Linear. A finding that lives only in an untracked file on one laptop is not
captured, it is parked where Sana's queue cannot see it.

TWO JOBS, ONE DEFINITION.

1. The capture-time filer. `prd_runner.py spillover add`, findings_writer's
   deferred auto-create and kipi-dsse's issue_findings deferred auto-create all
   import THIS file for `file_record()`, so there is one definition of "what a
   spillover row's Linear message says" and "how the filer's answer is read".
   Each caller keeps writing the ledger through its own existing append; this
   file never writes a ledger on their behalf.

2. The daily check (`main`). Reads the ledger(s) it is pointed at, retries the
   Linear link for open rows created on or after CREATED_AT_CUTOFF that have
   none, bounded per run, and files ONE summary alert (fingerprint-deduped by
   alert-to-linear) when rows stay unlinked. The link it records goes through
   prd_runner's `_spillover_record_link`, the ledger's existing locked write
   path, never a second writer.

WHAT IT DELIBERATELY DOES NOT DO. Rows created before CREATED_AT_CUTOFF are the
pre-existing backlog (open rows measured 2026-09-12: kipi-system 1,318, consulting 529, chief 3).
Bulk-filing them, and whether minors should be filed at all, are founder
decisions still pending, so the check skips them and prints their count on its
own line instead of folding it into the numbers it acts on.

EXIT CONTRACT (launchd-health reads LastExitStatus, so a non-zero here pages):
  0  every new open row is linked, or the summary alert about the rest landed
  1  the check could not do its job: a ledger or prd_runner could not be read,
     or rows stayed unlinked AND the summary alert failed. A job that cannot
     alert must not exit 0, or it goes quiet exactly when it matters.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILER = HERE / "alert-to-linear.py"

# Rows created before this instant are the pre-existing backlog: counted and
# printed, never filed by this check. Set to the moment the capture-time filer
# was written (date -u, 2026-09-13T01:30:20Z), so every row captured from then
# on is either filed at capture or retried here.
CREATED_AT_CUTOFF = "2026-09-13T01:30:00Z"

# Retries per run, across every ledger. A bound, so a Linear outage or a long
# un-synced instance cannot turn one run into a flood of tickets.
DEFAULT_RETRY_LIMIT = 20

FILER_TIMEOUT_SECONDS = 120

# States that mean "this row OWNS a Linear issue", the only ones a close may act
# on. `captured` is the KIPI_ALERT_CAPTURE hatch: the filer accepted the message
# into the capture file, which is the only delivery a test run is allowed to make.
TICKET_STATES = ("filed", "captured")
# States that mean "this row is in Linear", so the daily check never retries it.
# ASK-3949 added two that own NO ticket, so neither is ever closed:
#   appended  a comment on its PR's bundle ticket (another row owns the ticket)
#   rode      a comment on its own SOURCE ticket, because that PR capped or was
#             released and the source is the requeued work. Closing it would
#             close the work itself.
#   no-consumer  alert-to-linear refused it: nobody works this shape
#             (RULE-2026-12-13-CONSUMER, ASK-7043). The row is the record; a
#             retry would be refused again forever (PR #1177 review, major).
NO_CONSUMER = "no-consumer"
LINKED_STATES = TICKET_STATES + ("appended", "rode", NO_CONSUMER)
# `held` is the one state that is neither linked nor failed: the source's PR is
# still in flight, so whether it merges (one ticket) or caps (no ticket) is not
# known yet. The daily check re-decides it every run.
HELD = "held"
# Longest hold before the row files anyway. 7 days is above the PR-age tail the
# worker's WIP backstop uses (WIP_BACKSTOP_FLOOR_S, 3 days), so a PR that is
# still moving keeps its hold, and a parked source cannot hide a finding.
HOLD_MAX_DAYS = 7

# The source ticket's attempts-ledger markers that mean its PR capped or was
# released (linear-worker.sh wip_release, cap-ladder.py cap_sigs). Read only.
ATTEMPTS_FILE = Path(os.path.expanduser("~/.config/kipi/linear-worker-attempts.json"))


def max_attempts() -> int:
    """Asked at use, not at load: the filers load this file, and filing a finding asks for no limit."""
    spec = importlib.util.spec_from_file_location("cap_states_slc", Path(__file__).resolve().parent / "cap_states.py")
    caps = importlib.util.module_from_spec(spec); spec.loader.exec_module(caps)
    return caps.MAX_ATTEMPTS


PR_PREFIX = re.compile(r"^\s*PR #(\d+)\b")

# RULE-2026-09-12-A: a new minor is never queued. Instances that have not synced
# the refusal yet still write these; the check counts them and files nothing.
MINOR_CLASS = ("minor", "low", "nit")

_IDENT = re.compile(r"\b(?:filed|repeat #\d+ on) ([A-Z][A-Z0-9]*-\d+)\b")


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instant(value) -> datetime | None:
    """Parse a created_at as an INSTANT. Strings from different writers compare
    wrong as strings (a `+00:00` row sorts differently from a `Z` row)."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


CUTOFF = _instant(CREATED_AT_CUTOFF)


def is_new(rec: dict) -> bool:
    """On or after the cutoff. A missing or unparseable created_at is counted
    as pre-existing: the safe side of "do not flood Linear"."""
    created = _instant(rec.get("created_at"))
    return created is not None and created >= CUTOFF


def is_minor(rec: dict) -> bool:
    return str(rec.get("severity") or "minor").strip().lower() in MINOR_CLASS


def needs_close(rec: dict) -> bool:
    """A row that left the ledger while its capture ticket is still open.

    A row with `moved_to` did not leave: `spillover move` (ASK-6996) re-homed it
    and its copy in the fix repo carries the same ticket, which closes there when
    that repo resolves it. Canceling it here (PR #1132 review round 1) left the
    work with no ticket, and a moved promoted row with no gate at all.
    """
    link = rec.get("linear")
    if rec.get("moved_to"):
        return False
    return (rec.get("status") == "resolved" and isinstance(link, dict)
            and link.get("state") in TICKET_STATES and not link.get("closed_at"))


def is_linked(rec: dict) -> bool:
    link = rec.get("linear")
    return isinstance(link, dict) and link.get("state") in LINKED_STATES


def _row_key(sid: str) -> str:
    """A per-row word that survives alert-to-linear's fingerprint.

    why: that fingerprint strips paths, digits and hex before hashing, so it can
    collapse a flood of one alert into one ticket. A spillover id is `sp-` plus
    hex, which it strips, so two rows whose descriptions differ only by a path
    would land on ONE ticket. Mapping a hash of the id onto the letters g..v
    (none of them hex) gives a token it keeps: distinct rows get distinct
    tickets, and re-filing the SAME row still dedups onto its own ticket.
    """
    digest = hashlib.sha256(sid.encode("utf-8")).hexdigest()[:12]
    return "".join(chr(ord("g") + int(c, 16)) for c in digest)


# CLIENT-NAME MASK (ASK-7013). Every row's description reaches Linear through
# message_for() or _comment_body(), and spillover-promote.py's issue body comes
# through mask() too. Before this, `spillover add` sent the description as
# written, and a deal slug landed in an issue title (ASK-7002). The guard is
# the one source of tokens; this only applies it.
#
# Guard file ABSENT => warn and pass, the guard's own rule for an absent list: a
# clone with no guard has no client to protect and must not lose findings.
# Guard PRESENT but broken => mask() raises, and every caller turns that into a
# `failed` result the daily check retries (PR #1137 round 3: two callers let it
# escape and end the loop). Unmasked text is never sent by accident.
GUARD = HERE / "client-name-guard.py"
_GUARD: list = []


def _guard():
    if not _GUARD:
        if not GUARD.is_file():
            sys.stderr.write(f"spillover-linear-check: no guard at {GUARD}; "
                             "client names are NOT masked\n")
            _GUARD.append((None, []))
        else:
            spec = importlib.util.spec_from_file_location("client_name_guard_slc", GUARD)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _GUARD.append((mod, mod.load_tokens() or []))
    return _GUARD[0]


def mask(text: str) -> str:
    """`text` with every client/deal term replaced by the guard's placeholder."""
    mod, tokens = _guard()
    if mod is None or not tokens or not text:
        return text
    if hasattr(mod, "redact"):
        return mod.redact(text, tokens)
    # An instance whose guard predates --redact (#1129) still has hits(): mask
    # each hit with the same word boundary the guard uses.
    for t in sorted(mod.hits(text, tokens), key=len, reverse=True):
        text = re.sub(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", "[client]",
                      text, flags=re.IGNORECASE)
    return text


def message_for(rec: dict) -> str:
    """The alert text. Title is its first 110 chars, so the id leads."""
    sid = str(rec.get("id") or "?")
    desc = mask(" ".join(str(rec.get("description") or "").split()))[:600]
    sha = str(rec.get("reviewed_sha") or "").strip()[:12]
    seen = f" | reviewed at {sha}" if sha else ""  # the ledger is git-ignored; the ticket is what a reader sees
    return (f"spillover {sid} ({rec.get('severity') or 'minor'}) from "
            f"{rec.get('source') or '?'}: {desc}{seen} | owner {rec.get('owner') or 'sana'}"
            f" | resolve with prd_runner spillover resolve {sid} | key {_row_key(sid)}")


def parse_filer_output(code, stdout: str, stderr: str) -> dict:
    """Turn alert-to-linear's answer into the row's `linear` link."""
    link = {"exit": code, "at": _now_iso(), "identifier": None}
    match = _IDENT.search(stdout or "")
    if code == 0 and match:
        link.update(state="filed", identifier=match.group(1))
    elif code == 0 and "CAPTURED to" in (stderr or ""):
        link["state"] = "captured"
    elif code == 0 and ("refused (no consumer" in (stdout or "")
                        or "refused (not a failure" in (stdout or "")):
        # Terminal, not failed: the same row would be refused on every retry.
        link["state"] = NO_CONSUMER
        link["detail"] = (stdout or "").strip()[-300:]
    else:
        # Includes exit 0 with no identifier (a noise suppression): the row has
        # no issue, so it stays unlinked and the daily check retries it.
        link["state"] = "failed"
        link["detail"] = ((stderr or "") + (stdout or "")).strip()[-300:]
    return link


# --------------------------------------------------------------------------
# ASK-3949: one ticket per merged PR, zero for a capped or released PR
# --------------------------------------------------------------------------
#
# why: measured 2026-11-28, kipi-system's ledger filed 234 tickets in 14 days,
# one per row, while 1,427 owner:sana tickets sat open. A review of one PR filed
# 4 that day (ASK-5849/5856/5863/5866). And 31 of the 234 came from a source
# that was not Done: a PR that capped or was released, whose ticket goes back to
# the queue anyway. So the row is still written for every finding (the ledger
# is unchanged), and only the TICKET is decided here, in the one function every
# capture path and the daily check call.

SOURCE_BUNDLE = "/src"


def bundle_key(rec: dict, by_source: bool = True) -> str | None:
    """The PR a row came from, scoped by its source: `ASK-1/pr12`. One ledger
    holds reviews of PRs in several repos, so a bare PR number collides.

    A row that names no PR bundles by its source alone: `<source>/src`.
    why (ASK-6627): only "PR #N" rows bundled, and 81 of 137 spillover tickets
    filed 2026-12-01..07 named no PR, so a burst from one source (a test run, an
    analysis) filed one ticket per finding and inflow rose from ~29 to ~37 a day.
    `by_source=False` is the old PR-only key, kept for replay's report labels."""
    m = PR_PREFIX.match(str(rec.get("description") or ""))
    if m:
        return f"{rec.get('source') or '?'}/pr{m.group(1)}"
    source = rec.get("source")
    return f"{source}{SOURCE_BUNDLE}" if (by_source and source) else None


def fate(entry) -> str:
    """What the source's PR became: capped | merged | pending | file.

    `entry` is {"state": <Linear state type>, "attempts": {...}} or None. None
    (no key, no network, a test with no fate file) answers `file`: the old
    behaviour, so an unreadable fate fails toward a visible ticket, never toward
    a finding nobody sees.
    """
    if not isinstance(entry, dict):
        return "file"
    state = str(entry.get("state") or "")
    # Done wins over every cap marker: wip_released_* and review_escalated_* are
    # never cleared, and 72 of 440 live attempts entries carried one on
    # 2026-11-28, so a resumed-and-merged source would otherwise ride its Done
    # ticket and the finding would reach nobody (PR #933 review round 1).
    if state == "completed":
        return "merged"
    att = entry.get("attempts") if isinstance(entry.get("attempts"), dict) else {}
    count = att.get("count")
    if (att.get("capout") or (isinstance(count, int) and count >= max_attempts())
            or any(str(k).startswith(("wip_released", "review_escalated_")) and att[k]
                   for k in att)):
        return "capped"
    if state in ("backlog", "unstarted", "started", "triage"):
        return "pending"
    return "file"  # canceled, unknown: keep the finding visible


def _bundle_ticket(rec: dict, rows) -> str | None:
    """The open bundle ticket of rec's PR (or source), if another row already owns one.

    A ticket that spillover-promote.py adopted collects nothing more (PR #1163 review,
    majors in rounds 1 and 2): promotion turns the capture ticket into real work, so a
    later finding appended there is buried in unrelated work and marked linked, and
    nothing retries it. Every row naming that ticket is refused, the promoted head AND
    the siblings already appended to it, because each carries the same identifier."""
    key = bundle_key(rec)
    if key is None:
        return None
    adopted = _promoted_tickets(rows)
    for other in rows:
        if other.get("id") == rec.get("id") or bundle_key(other) != key:
            continue
        link = other.get("linear")
        if not (isinstance(link, dict) and link.get("state") in ("filed", "captured", "appended")
                and not link.get("closed_at")):
            continue
        ident = link.get("identifier") or f"captured:{other.get('id')}"
        if other.get("status") != "promoted" and ident not in adopted:
            return ident
    return None


def _promoted_tickets(rows) -> set:
    """Every ticket identifier a promoted row owns: its capture ticket and linear_ref."""
    out = set()
    for row in rows:
        if row.get("status") != "promoted":
            continue
        link = row.get("linear") if isinstance(row.get("linear"), dict) else {}
        out.update(v for v in (link.get("identifier"), row.get("linear_ref"),
                               f"captured:{row.get('id')}") if v)
    return out


def route(rec: dict, rows, fate_name: str) -> tuple:
    """(action, identifier): file | append | ride | hold. Pure."""
    if fate_name == "capped":
        return "ride", rec.get("source")
    if fate_name == "pending":
        return "hold", None
    ident = _bundle_ticket(rec, rows)
    return ("append", ident) if ident else ("file", None)


_FATES: dict = {}


def fate_of(source) -> dict | None:
    """Read-only: the source's Linear state type and its attempts entry.

    Tests hand fates in through KIPI_SPILLOVER_FATES (a JSON file). A test run
    or a capture run with no fate file never asks Linear: it answers None.
    """
    if not source:
        return None
    path = os.environ.get("KIPI_SPILLOVER_FATES")
    if path:
        try:
            return (json.loads(Path(path).read_text()) or {}).get(source)
        except Exception:  # noqa: BLE001
            return None
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("KIPI_ALERT_CAPTURE"):
        return None
    if source in _FATES:
        return _FATES[source]
    entry = None
    try:
        res = _load_alert_module()._load_linear().graphql(
            "query($id:String!){issue(id:$id){state{type}}}", {"id": source})
        state = (((res or {}).get("issue") or {}).get("state") or {}).get("type")
        if state:
            att = {}
            if ATTEMPTS_FILE.is_file():
                att = (json.loads(ATTEMPTS_FILE.read_text()) or {}).get(source) or {}
            entry = {"state": state, "attempts": att if isinstance(att, dict) else {}}
    except Exception:  # noqa: BLE001
        entry = None
    _FATES[source] = entry
    return entry


def post_comment(ident: str, body: str) -> bool:
    """One comment on an existing issue. Same test contract as close_record."""
    try:
        body = mask(body)  # the chokepoint for every comment this file posts (ASK-7013)
    except Exception:  # noqa: BLE001 -- a broken guard: not sent, and the caller records `failed`
        return False
    capture = os.environ.get("KIPI_ALERT_CAPTURE")
    if capture:
        try:
            with open(capture, "a", encoding="utf-8") as fh:
                fh.write(f"spillover-comment {ident} {' '.join(body.split())}\n")
            return True
        except OSError:
            return False
    if os.environ.get("PYTEST_CURRENT_TEST") or not ident or ident.startswith("captured:"):
        return False
    try:
        ln = _load_alert_module()._load_linear()
        issue = (ln.graphql(ISSUE_FOR_CLOSE, {"id": ident}) or {}).get("issue") or {}
        if not issue.get("id"):
            return False
        res = ln.graphql(COMMENT_CREATE, {"input": {"issueId": issue["id"], "body": body}})
        return bool(((res or {}).get("commentCreate") or {}).get("success"))
    except Exception:  # noqa: BLE001
        return False


def _comment_body(rec: dict, why: str) -> str:
    sid = str(rec.get("id") or "?")
    desc = mask(" ".join(str(rec.get("description") or "").split()))[:600]
    sha = str(rec.get("reviewed_sha") or "").strip()[:12]
    seen = f" (reviewed at {sha})" if sha else ""  # PR #1051 review: a bundled or riding row shows its head too
    return (f"Spillover `{sid}` ({rec.get('severity') or 'minor'}) from "
            f"{rec.get('source') or '?'}: {desc}{seen}\n\n{why} Resolve with "
            f"`prd_runner spillover resolve {sid}`. Posted by spillover-linear-check.py (ASK-3949).")


_RUNNER = []


def _ledger_rows(repo_root) -> list:
    """Read-only last-write-wins view of the repo's ledger, for the bundle lookup.

    Through prd_runner's reader, the ledger's one definition: it resolves every
    worktree to the main checkout's ledger (_ledger_root). Reading
    repo_root/.prd-os here saw an EMPTY ledger from a worker's issue tree and
    from the kipi-scheduled job tree, so the per-PR bundle never formed there
    (ASK-3949 live proof). The direct read is only the fallback when prd_runner
    cannot load.
    """
    try:
        if not _RUNNER:
            _RUNNER.append(_load_runner())
        return list(_RUNNER[0]._read_spillover(types.SimpleNamespace(repo_root=Path(repo_root))).values())
    except Exception:  # noqa: BLE001
        pass
    items: dict = {}
    path = Path(repo_root) / ".prd-os" / "spillover.jsonl"
    try:
        lines = path.read_text().splitlines() if path.is_file() else []
    except OSError:
        lines = []
    for raw in lines:
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("id"):
            items[rec["id"]] = rec
    return list(items.values())


def file_record(rec: dict, repo_root) -> dict:
    """The one decision of what Linear gets for a row. Never raises.

    merged or unknown fate: the first row of a PR files the ticket, a later row
    of the same PR appends to it. capped or released: a comment on the source
    ticket, no new ticket. in flight: `held`, re-decided by the daily check.
    A failure becomes a `failed` link the daily check retries, never a lost row.
    """
    try:
        fate_name = fate(fate_of(rec.get("source")))
        created = _instant(rec.get("created_at"))
        if (fate_name == "pending" and created is not None
                and (datetime.now(timezone.utc) - created).days >= HOLD_MAX_DAYS):
            # A hold is bounded: a source parked in Backlog for good would keep
            # its finding out of Linear forever (PR #933 review round 1).
            fate_name = "file"
        action, ident = route(rec, _ledger_rows(repo_root), fate_name)
    except Exception:  # noqa: BLE001
        action, ident = "file", None
    if action == "hold":
        return {"state": HELD, "exit": 0, "identifier": None, "at": _now_iso()}
    if action in ("append", "ride"):
        why = ("Appended to this PR's bundle ticket instead of a new ticket."
               if action == "append" else
               "This PR capped or was released, so the finding rides this requeued "
               "ticket instead of a new one.")
        try:
            body = _comment_body(rec, why)
        except Exception as exc:  # noqa: BLE001 -- a broken guard (PR #1137 round 3 minor)
            return {"state": "failed", "exit": None, "identifier": None, "at": _now_iso(),
                    "detail": f"mask failed: {type(exc).__name__}"}
        if post_comment(str(ident or ""), body):
            return {"state": "appended" if action == "append" else "rode", "exit": 0,
                    "identifier": ident, "at": _now_iso()}
        return {"state": "failed", "exit": None, "identifier": None, "at": _now_iso(),
                "detail": f"{action} comment on {ident} did not land"}
    return _file_ticket(rec, repo_root)


def _file_ticket(rec: dict, repo_root) -> dict:
    """File one row through alert-to-linear.py. Never raises: a filer failure
    becomes a `failed` link the daily check retries, never a lost row."""
    if not FILER.is_file():
        return {"state": "failed", "exit": None, "identifier": None,
                "at": _now_iso(), "detail": f"no filer at {FILER}"}
    env = dict(os.environ)
    # Route the ticket to the ledger's own repo's Linear project.
    env.setdefault("KIPI_ALERT_REPO_PATH", str(repo_root))
    try:
        res = subprocess.run([sys.executable, str(FILER), message_for(rec)],
                             capture_output=True, text=True, env=env,
                             timeout=FILER_TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001
        return {"state": "failed", "exit": None, "identifier": None,
                "at": _now_iso(), "detail": repr(exc)[:300]}
    return parse_filer_output(res.returncode, res.stdout, res.stderr)


ISSUE_FOR_CLOSE = ('query($id:String!){issue(id:$id){id identifier state{type} '
                   'team{states{nodes{id type}}}}}')
ISSUE_SET_STATE = ('mutation($id:String!,$input:IssueUpdateInput!)'
                   '{issueUpdate(id:$id,input:$input){success}}')
COMMENT_CREATE = ('mutation($input:CommentCreateInput!)'
                  '{commentCreate(input:$input){success}}')


def _load_alert_module():
    spec = importlib.util.spec_from_file_location("alert_to_linear_slc", FILER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def close_record(rec: dict, repo_root, ln=None) -> dict:
    """Close the capture ticket of a row that left the ledger (review F2, PR #344).

    why: the ticket is Sana's view of the row. A voided row whose ticket stays
    open is work that does not exist, sitting in the queue a worker drains, and
    nothing else ever closes it. Voided -> canceled, fixed -> completed, with a
    comment saying which. Same test contract as the filer: KIPI_ALERT_CAPTURE
    receives a line instead of a Linear write, and a pytest run with no capture
    is refused. Never raises; a failure is retried by the next run.
    """
    sid = str(rec.get("id") or "?")
    link = rec.get("linear") or {}
    ident = link.get("identifier")
    target = "canceled" if rec.get("void_reason") else "completed"
    # Masked here, before the capture line and the Linear comment (PR #1137
    # review round 1): a void reason is free text an agent wrote, same as a
    # description, and reached Linear unmasked through this close path.
    try:
        reason = mask(str(rec.get("void_reason") or rec.get("resolution_ref")
                          or "resolved in the spillover ledger"))
    except Exception as exc:  # noqa: BLE001 -- a broken guard: retried next run, never a dead loop
        return {"close": "failed", "detail": f"mask failed: {type(exc).__name__}"}
    capture = os.environ.get("KIPI_ALERT_CAPTURE")
    if ln is None and capture:
        try:
            with open(capture, "a", encoding="utf-8") as fh:
                fh.write(f"spillover-close {sid} {ident or 'captured'} {target}: {reason}\n")
        except OSError as exc:
            return {"close": "failed", "detail": repr(exc)[:300]}
        return {"close": target, "closed_at": _now_iso()}
    if ln is None and os.environ.get("PYTEST_CURRENT_TEST"):
        return {"close": "failed", "detail": "refused under pytest"}
    if not ident:
        return {"close": "failed", "detail": "no Linear identifier on the row"}
    try:
        if ln is None:
            ln = _load_alert_module()._load_linear()
        issue = (ln.graphql(ISSUE_FOR_CLOSE, {"id": ident}) or {}).get("issue") or {}
        if not issue.get("id"):
            return {"close": "failed", "detail": f"{ident} not found"}
        if ((issue.get("state") or {}).get("type") or "") in ("completed", "canceled"):
            return {"close": "already-closed", "closed_at": _now_iso()}
        states = ((issue.get("team") or {}).get("states") or {}).get("nodes") or []
        state_id = (_load_alert_module()._gate().done_state(states, reason) if target == "completed" else
                    next((st["id"] for st in states if st.get("type") == "canceled"), None))
        if not state_id:
            return {"close": "failed", "detail": f"no {target} state on the team"}
        ln.graphql(COMMENT_CREATE, {"input": {"issueId": issue["id"], "body": (
            f"Spillover row `{sid}` left the ledger ({target}): {reason}. "
            "Closed by spillover-linear-check.py.")}})
        res = ln.graphql(ISSUE_SET_STATE, {"id": issue["id"], "input": {"stateId": state_id}})
        if not ((res or {}).get("issueUpdate") or {}).get("success"):
            return {"close": "failed", "detail": "issueUpdate did not succeed"}
        return {"close": target, "closed_at": _now_iso()}
    except Exception as exc:  # noqa: BLE001
        return {"close": "failed", "detail": repr(exc)[:300]}


# --------------------------------------------------------------------------
# The daily check
# --------------------------------------------------------------------------

def _load_runner():
    """prd_runner from this checkout: its lock + append are the ledger's one
    write path, and its reader is the one definition of last-write-wins."""
    scripts = HERE.parents[2] / "plugins" / "prd-os" / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location("prd_runner_slc", scripts / "prd_runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _repo_root_of(target: str) -> Path:
    p = Path(target).expanduser().resolve()
    if p.is_file() and p.name.endswith(".jsonl"):
        return p.parent.parent
    return p


def _summary_message(per_ledger: list, limit: int) -> str:
    counts = ", ".join(f"{name} {n}" for name, n in per_ledger)
    return ("spillover-linear-check: open spillover rows captured after the "
            "capture-filing cutoff still have no Linear issue after this run's "
            f"retries. Unlinked per ledger: {counts}. Each run retries up to {limit}. "
            "Rows from before the cutoff are the pre-existing backlog and are not "
            "counted here.")


def replay(rows: list, fates, legacy: bool = False, now: datetime | None = None) -> dict:
    """Count what the filer WOULD do for `rows`, in created order. Writes nothing.

    `fates(source)` gives the fate entry `fate_of` would. legacy=True is the
    pre-ASK-3949 route (every row files a ticket): the before number. With
    `now`, a hold older than HOLD_MAX_DAYS files, as file_record does.
    """
    seen: list = []
    total = {"tickets": 0, "appended": 0, "rode": 0, "held": 0, "by_group": {}}
    for rec in sorted(rows, key=lambda r: _instant(r.get("created_at")) or CUTOFF):
        fate_name = fate(fates(rec.get("source")))
        created = _instant(rec.get("created_at"))
        if (fate_name == "pending" and now is not None and created is not None
                and (now - created).days >= HOLD_MAX_DAYS):
            fate_name = "file"
        action, ident = ("file", None) if legacy else route(rec, seen, fate_name)
        label = bundle_key(rec, by_source=False) or str(rec.get("source") or "?")
        g = total["by_group"].setdefault(
            label, {"rows": 0, "tickets": 0, "appended": 0, "rode": 0, "held": 0})
        g["rows"] += 1
        state = {"file": "filed", "append": "appended", "ride": "rode", "hold": HELD}[action]
        key = {"file": "tickets", "append": "appended", "ride": "rode", "hold": "held"}[action]
        g[key] += 1
        total[key] += 1
        seen.append(dict(rec, linear={"state": state, "identifier": ident or (
            f"captured:{rec.get('id')}" if action == "file" else None)}))
    return total


def _replay_main(targets: list, since: str) -> int:
    """`--replay-since`: before/after ticket counts for rows created since then,
    with each source's fate as Linear and the attempts ledger say NOW. Read only."""
    start = _instant(since)
    if start is None:
        print(f"--replay-since: not a timestamp: {since}", file=sys.stderr)
        return 2
    for target in targets:
        rows = [r for r in _ledger_rows(_repo_root_of(target))
                if (_instant(r.get("created_at")) or CUTOFF) >= start and not is_minor(r)]
        before, after = replay(rows, fate_of, legacy=True), replay(rows, fate_of, now=datetime.now(timezone.utc))
        multi = sum(1 for k, g in after["by_group"].items() if "/pr" in k and g["tickets"] > 1)
        print(f"replay {_repo_root_of(target).name} since {since}: rows={len(rows)} "
              f"tickets_before={before['tickets']} tickets_after={after['tickets']} "
              f"appended={after['appended']} rode={after['rode']} held={after['held']} "
              f"pr_groups_with_more_than_one_ticket={multi}")
    return 0


def _job_effect():
    """job_effect.py beside this file, the one writer of job receipts (ASK-7791)."""
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location("job_effect", Path(__file__).resolve().parent / "job_effect.py")
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("targets", nargs="+", help="repo roots or spillover.jsonl paths")
    ap.add_argument("--limit", type=int, default=DEFAULT_RETRY_LIMIT,
                    help="max rows to retry per run, across all ledgers")
    ap.add_argument("--dry-run", action="store_true", help="count only; file nothing")
    ap.add_argument("--replay-since", metavar="ISO",
                    help="read only: tickets the old and new route would file since ISO")
    args = ap.parse_args(argv)
    if args.replay_since:
        return _replay_main(args.targets, args.replay_since)

    try:
        runner = _load_runner()
    except Exception as exc:  # noqa: BLE001
        print(f"spillover-linear-check: cannot load prd_runner ({exc!r})", file=sys.stderr)
        return 1

    budget = max(args.limit, 0)
    close_budget = max(args.limit, 0)
    failed_read = False
    guard_broken = False
    totals = {"open": 0, "backlog": 0, "filed": 0, "still": 0,
              "planned": 0, "done": 0, "failed": 0}
    per_ledger = []
    for target in args.targets:
        root = _repo_root_of(target)
        name = root.name
        is_primary = target == args.targets[0]
        # A primary checkout with no ledger file is the sp-32d50642 shape (a detached
        # kipi-scheduled tree): is_dir() alone passed it and the check printed open=0.
        if is_primary and root.is_dir() and not (root / ".prd-os" / "spillover.jsonl").is_file():
            print(f"spillover-linear-check {name}: no primary ledger at {root}", file=sys.stderr)
            failed_read = True
            continue
        if not root.is_dir():
            if is_primary:
                # The first root is this job's own ledger (PR #1046 review): absent, the daily
                # check would report healthy forever on a layout it cannot read. Siblings stay optional.
                print(f"spillover-linear-check {name}: no primary ledger at {root}", file=sys.stderr)
                failed_read = True
            else:
                print(f"spillover-linear-check {name}: no repo at {root} (skipped)")
            continue
        cfg = types.SimpleNamespace(repo_root=root)
        try:
            items = runner._read_spillover(cfg)
        except Exception as exc:  # noqa: BLE001
            print(f"spillover-linear-check {name}: cannot read ledger ({exc!r})",
                  file=sys.stderr)
            failed_read = True
            continue
        open_rows = [r for r in items.values() if r.get("status") == "open"]
        backlog = [r for r in open_rows if not is_new(r) and not is_linked(r)]
        new_all = [r for r in open_rows if is_new(r)]
        new_minor = [r for r in new_all if is_minor(r)]
        new_rows = [r for r in new_all if not is_minor(r)]
        already = [r for r in new_rows if is_linked(r)]
        todo = sorted((r for r in new_rows if not is_linked(r)),
                      key=lambda r: _instant(r.get("created_at")))
        filed_now = commented_now = failed_now = held_now = refused_now = 0
        for rec in todo:
            if args.dry_run or budget <= 0:
                break
            link = file_record(rec, root)
            if link.get("state") == HELD:
                # A hold writes nothing to Linear, so it spends no budget: a week
                # of in-flight PRs must not starve the rows that can be filed.
                # An unchanged hold is not re-appended: the ledger would grow a
                # full row per held finding per run (PR #933 review round 1).
                if (rec.get("linear") or {}).get("state") != HELD:
                    runner._spillover_record_link(cfg, rec["id"], link)
                held_now += 1
                continue
            runner._spillover_record_link(cfg, rec["id"], link)
            budget -= 1
            if link.get("state") in TICKET_STATES:
                filed_now += 1
            elif link.get("state") == NO_CONSUMER:
                # Its own count: no comment was posted (PR #1177 review round 2).
                refused_now += 1
            elif link.get("state") in LINKED_STATES:
                commented_now += 1
            else:
                failed_now += 1
        still = len(todo) - filed_now - commented_now - held_now - refused_now
        closed_now = close_failed = 0
        # A bundle ticket closes with its LAST row: a row still open that
        # appended to it keeps it open (ASK-3949). Re-read AFTER the filing loop:
        # the snapshot above predates this run's appends, and a gate on it closed
        # a ticket in the same run that appended to it (PR #933 review round 1).
        if not args.dry_run:
            try:
                items = runner._read_spillover(cfg)
            except Exception:  # noqa: BLE001
                pass
        # A captured head has no identifier; its appends name it `captured:<id>`.
        open_appends = {(r.get("linear") or {}).get("identifier") for r in items.values()
                        if r.get("status") == "open"
                        and (r.get("linear") or {}).get("state") == "appended"} - {None}
        for rec in [r for r in items.values() if needs_close(r)
                    and not ({(r.get("linear") or {}).get("identifier"),
                              f"captured:{r.get('id')}"} & open_appends)]:
            if args.dry_run or close_budget <= 0:
                break
            close_budget -= 1
            close = close_record(rec, root)
            if close.get("closed_at"):
                runner._spillover_record_close(cfg, rec["id"], close)
                closed_now += 1
            else:
                close_failed += 1
                # A broken guard is a machine fault, not a Linear blip: before PR #1180
                # mask() raised and the run exited 1. Catching it per row must not turn
                # that into a clean exit 0 with no alert (PR #1180 review minor 1).
                if str(close.get("detail", "")).startswith("mask failed"):
                    guard_broken = True
        per_ledger.append((name, still))
        totals["open"] += len(open_rows)
        totals["backlog"] += len(backlog)
        totals["filed"] += filed_now
        totals["still"] += still
        # ASK-7791: planned = rows that spent filing budget plus closes tried; a
        # refused_no_consumer is planned work that reached no one, so it is failed.
        # On 13 of 21 sampled runs it was >0 with exit 0 and nothing read it.
        attempted = filed_now + commented_now + refused_now + failed_now
        totals["planned"] += attempted + closed_now + close_failed
        totals["done"] += filed_now + commented_now + closed_now
        totals["failed"] += refused_now + failed_now + close_failed
        print(f"spillover-linear-check {name}: open={len(open_rows)} "
              f"pre_cutoff_unlinked={len(backlog)} new_open={len(new_rows)} "
              f"already_linked={len(already)} filed_now={filed_now} "
              f"commented_now={commented_now} refused_no_consumer={refused_now} failed_now={failed_now} held_now={held_now} still_unlinked={still} "
              f"new_minor_skipped={len(new_minor)} closed_now={closed_now} "
              f"close_failed={close_failed}")

    print(f"spillover-linear-check TOTAL: open={totals['open']} "
          f"filed_now={totals['filed']} still_unlinked={totals['still']}")
    print(f"pre-existing unlinked backlog (created before {CREATED_AT_CUTOFF}, "
          f"not filed by this check): {totals['backlog']}")

    rc = 1 if failed_read or guard_broken else 0
    if not args.dry_run:
        _job_effect().record("com.kipi.spillover-linear-check", totals["planned"],
                             totals["done"], totals["failed"])
    if guard_broken:
        print("spillover-linear-check: client-name guard is broken; closes refused until it loads")
    if totals["still"] and not args.dry_run:
        msg = _summary_message(per_ledger, args.limit)
        try:
            res = subprocess.run([sys.executable, str(FILER), msg], capture_output=True,
                                 text=True, timeout=FILER_TIMEOUT_SECONDS)
            code, out = res.returncode, (res.stdout + res.stderr).strip()
        except Exception as exc:  # noqa: BLE001
            code, out = 1, repr(exc)
        print(f"summary alert: exit {code}: {out[-300:]}")
        if code != 0:
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())

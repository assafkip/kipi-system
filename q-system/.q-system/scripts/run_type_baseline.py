#!/usr/bin/env python3
"""run_type_baseline: one instrument for every token-reduction part (ASK-6015, program ASK-6014).

Per run type (interactive, subagent, fleet worker, PR reviewer, chief bot, headless
one-shots) it prints: start-up size (context_first), requests per run, tokens and
dollars per day per model, a cost split (input, output, cache read, cache write),
and the start-up parts split (startup_census.parts buckets).

Why this exists: run_tokens.py has no model field and no dollars; startup_census.py
has no dollars. A later part could only claim a cut by changing the instrument it
measured with. This is the one instrument, run before and after.

Reads transcripts under ~/.claude/projects (read only). Imports startup_census.parts
and run_tokens.report from this directory, so the load path is the copy you run.

Usage:
  run_type_baseline.py [--since DAYS] [--out ROWS.jsonl] [--class NAME] [--table] [--parts]
  With neither --table nor --parts, the run-type table prints.

Price table PRICES: $/MTok (input, output, cache read). Source: claude-api skill,
cached 2026-11-03. Cache write 5m = 1.25x input, 1h = 2x input (same source).
DERIVED, not listed: the claude-opus-5 cache read of $0.50 is the standard 0.1x
ratio of its $5 input, not a listed price. Every other cache-read figure below is
the same 0.1x ratio unless the skill lists it otherwise; re-check against the skill
when it is re-cached.

Scar (prototype, 2026-11-30): a request whose model is "<synthetic>" was skipped, so a
transcript holding only those had zero requests and vanished from the table with no
trace. A price miss must read UNPRICED, never $0 and never gone. cost() therefore
counts those requests and files their dollars under "UNPRICED:<model>".
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import os
import re
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_tokens as rt  # noqa: E402
import startup_census as sc  # noqa: E402

# $/MTok: (input, output, cache_read). See the module docstring for the source and
# for the one derived figure (claude-opus-5 cache read).
PRICES = {
    "claude-fable-5-2": (8, 40, 0.2),
    "claude-fable-5-1": (10, 50, 0.25),  # same page and day; 1 was the Fable 5 price
    "claude-fable-5": (10, 50, 1),
    "claude-opus-5-6": (4, 20, 0.2),  # platform.claude.com pricing page, read 2026-12-28
    "claude-opus-5-5": (4, 20, 0.2),
    "claude-opus-5": (5, 25, 0.5),  # cache read DERIVED: 0.1x of $5 input
    "claude-opus-4-8": (5, 25, 0.5),
    "claude-sonnet-5-6": (2, 10, 0.1),  # platform.claude.com pricing page, read 2026-12-27
    "claude-sonnet-5-5": (2, 10, 0.1),
    "claude-sonnet-5": (2, 10, 0.2),
    "claude-haiku-5-5": (0.1, 0.5, 0.01),
    "claude-haiku-4-5": (1, 5, 0.1),
}
WRITE_5M, WRITE_1H = 1.25, 2.0

DEFAULT_ROOT = os.path.expanduser("~/.claude/projects")


def price(model: str):
    """Longest-prefix match, so claude-opus-5-5 never falls into claude-opus-5. A version with no
    row of its own (claude-opus-5-9) is None, never its major's price (PR 1805 review)."""
    for k in sorted(PRICES, key=len, reverse=True):
        if model.startswith(k) and not re.match(r"-\d{1,2}(?!\d)", model[len(k):]):
            return PRICES[k]
    return None


def classify(path: str, recs: list, meta: dict | None, root: str = DEFAULT_ROOT) -> str:
    d = os.path.relpath(path, root).split(os.sep)[0]
    if f"{os.sep}subagents{os.sep}" in path:
        t = (meta or {}).get("agentType", "?")
        return "subagent:" + ("sana" if t == "sana" else "Explore" if t == "Explore" else "other")
    ent = next((r.get("entrypoint") for r in recs if r.get("entrypoint")), "")
    if ent in ("cli", "claude-desktop"):  # desktop app = a human typing too (PR #951 review, F5)
        return "interactive"
    first = ""
    for r in recs:
        if r.get("type") == "user":
            c = (r.get("message") or {}).get("content", "")
            first = c if isinstance(c, str) else json.dumps(c)
            break
    if "review-trees" in d or "review-scratch" in d or first.startswith("You are reviewing a pull request"):
        return "pr-reviewer" if "voiceloop" not in d else "pr-reviewer(voiceloop-check)"
    if "Linear issue ASK-" in first[:120] and first.startswith("You are Sana"):
        return "fleet-worker"
    if "voiceloop-headless" in d:
        return "voiceloop-headless"
    if d.endswith("projects-chief") or "chief" in d:
        return "chief-bot"
    if "content-engine" in d:
        return "content-engine"
    if d.endswith("-T"):
        return "tmp-headless(fable-rca/escalate)"
    if d == "-Users-assafkipnis":
        return "home-headless"
    return "other-headless"


def _ts(r: dict):
    """Epoch seconds of a record's own timestamp, or None when absent or unparseable."""
    v = r.get("timestamp")
    if not isinstance(v, str):
        return None
    try:
        return datetime.datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def cost(recs: list, cut: float | None = None):
    """(requests, tokens by model, usd by model, usd by component, unpriced requests).

    `requests` counts API calls (synthetic stand-ins excluded, matching the prototype's
    request medians); `unpriced requests` counts every request with no price, synthetic
    ones included, so a synthetic-only run is reported UNPRICED with requests 0.

    One request per message id, at its largest output snapshot (the rule run_tokens
    ports): Claude Code writes one record per content block with the same id.
    """
    best: dict = {}
    synth: set = set()
    for r in recs:
        if r.get("type") != "assistant" or r.get("isApiErrorMessage"):
            continue
        # Window by the request's own timestamp, not the file's mtime: a resumed session
        # carries weeks of old spend in one recently touched file (PR #951 review, F1:
        # $189.99 counted vs $1.32 in-window). A record with no timestamp is kept, since
        # the mtime prefilter in collect() already vouches for the file.
        t = _ts(r)
        if cut is not None and t is not None and t < cut:
            continue
        m = r.get("message") or {}
        if not m.get("id") or not isinstance(m.get("usage"), dict):
            continue
        u = m["usage"]
        if (m.get("model") or "").startswith("<"):
            # "<synthetic>" is Claude Code's own stand-in record (no API call, zero usage).
            # It is not a request, but a run holding only these must stay visible.
            synth.add(m["id"])
            continue
        h = best.get(m["id"])
        if h is None or (u.get("output_tokens") or 0) > (h[0].get("output_tokens") or 0):
            best[m["id"]] = (u, m.get("model") or "?")
    tok: collections.Counter = collections.Counter()
    usd: collections.Counter = collections.Counter()
    comp: collections.Counter = collections.Counter()
    unpriced = 0
    if synth:
        usd["UNPRICED:<synthetic>"] += 0
        tok["<synthetic>"] += 0
        unpriced += len(synth)
    for u, model in best.values():
        cc = u.get("cache_creation") or {}
        w1h = cc.get("ephemeral_1h_input_tokens") or 0
        w = u.get("cache_creation_input_tokens") or 0
        w5 = max(w - w1h, 0)
        i, o, cr = u.get("input_tokens") or 0, u.get("output_tokens") or 0, u.get("cache_read_input_tokens") or 0
        tok[model] += i + o + cr + w
        p = price(model)
        if p is None:
            usd["UNPRICED:" + model] += 0
            unpriced += 1
            continue
        parts = {
            "in": i * p[0] / 1e6,
            "out": o * p[1] / 1e6,
            "read": cr * p[2] / 1e6,
            "write": (w5 * p[0] * WRITE_5M + w1h * p[0] * WRITE_1H) / 1e6,
        }
        for k, v in parts.items():
            comp[k] += v
        usd[model] += sum(parts.values())
    return len(best), dict(tok), dict(usd), dict(comp), unpriced


def build_row(f: str, root: str = DEFAULT_ROOT, cut: float | None = None):
    """One transcript -> one row, or None when it holds no assistant request at all."""
    recs, bad = [], 0
    try:
        # errors="replace": a torn UTF-8 tail becomes one unparseable line (skipped and
        # counted below) instead of a UnicodeDecodeError that aborts the walk (sp-a6c7ae50).
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    recs.append(json.loads(line))
                except ValueError:
                    # A read racing an append leaves a half line; dropping the whole run for
                    # it lost $0.73 of a valid file (PR #951 review, F3). Skip the line, say so.
                    bad += 1
    except OSError as e:
        print("UNREADABLE", f, e, file=sys.stderr)
        return None
    if bad:
        print("SKIPPED-LINES", bad, f, file=sys.stderr)
    meta = None
    mp = f[:-6] + ".meta.json"
    if os.path.exists(mp):
        try:
            with open(mp) as fh:
                meta = json.load(fh)
        except (OSError, ValueError):
            meta = None
    reqs, tok, usd, comp, unpriced = cost(recs, cut)
    if reqs == 0 and unpriced == 0:
        return None
    return {
        "file": f, "class": classify(f, recs, meta, root), "requests": reqs, "tokens": tok, "usd": usd,
        "comp": comp, "unpriced_requests": unpriced,
        "context_first": rt.report([f]).get("context_first"), "parts": sc.parts(recs),
        "mtime": os.path.getmtime(f), "skipped_lines": bad, "meta_model": (meta or {}).get("model"),
    }


def collect(root: str, since_days: float, only_class: str | None = None) -> list:
    cut = time.time() - since_days * 86400
    rows = []
    for dirpath, _, names in os.walk(root):
        for nm in sorted(names):
            if not nm.endswith(".jsonl"):
                continue
            f = os.path.join(dirpath, nm)
            if os.path.getmtime(f) < cut:
                continue
            row = build_row(f, root, cut)
            if row is None or (only_class and row["class"] != only_class):
                continue
            rows.append(row)
    return rows


def run_type_table(rows: list, days: float) -> str:
    g = collections.defaultdict(list)
    for r in rows:
        g[r["class"]].append(r)
    head = ("class | runs | ctx_first median | req median | $/run median | $/day | Mtok/day | "
            "$/day in | out | read | write | unpriced req | models ($ total)")
    out = [head]
    tot = 0.0
    tot_unpriced = 0
    for c, rs_all in sorted(g.items(), key=lambda kv: -sum(sum(r["usd"].values()) for r in kv[1])):
        rs = [r for r in rs_all if r["requests"] > 0]
        only = len(rs_all) - len(rs)
        if not rs:
            n_up = sum(r["unpriced_requests"] for r in rs_all)
            tot_unpriced += n_up
            out.append(f"{c} | 0 | - | - | - | 0.00 | 0.0 | - | - | - | - | {n_up} | unpriced-only runs: {only}")
            continue
        usd = [sum(r["usd"].values()) for r in rs]
        tok = sum(sum(r["tokens"].values()) for r in rs)
        cf = [r["context_first"] for r in rs if r["context_first"]]
        mod: collections.Counter = collections.Counter()
        comp: collections.Counter = collections.Counter()
        for r in rs:
            for m, v in r["usd"].items():
                mod[m] += v
            for k, v in r["comp"].items():
                comp[k] += v
        up = sum(r.get("unpriced_requests", 0) for r in rs_all)
        tot += sum(usd)
        tot_unpriced += up
        out.append(
            f"{c} | {len(rs)} | {int(statistics.median(cf)) if cf else '-'} | "
            f"{int(statistics.median([r['requests'] for r in rs]))} | {statistics.median(usd):.3f} | "
            f"{sum(usd) / days:.2f} | {tok / days / 1e6:.1f} | "
            f"{comp['in'] / days:.2f} | {comp['out'] / days:.2f} | {comp['read'] / days:.2f} | {comp['write'] / days:.2f} | "
            f"{up} | " + ", ".join(f"{m.replace('claude-', '')}:{v:.0f}" for m, v in mod.most_common(3))
            + (f" | unpriced-only runs: {only}" if only else ""))
    out.append(f"total $/day {tot / days:.2f}")
    out.append(f"UNPRICED requests (model not in the price table, counted at $0 and flagged): {tot_unpriced}")
    return "\n".join(out)


def bucket(k: str) -> str:
    if k == "tools.builtin":
        return "F_builtin_tools"
    if k.startswith("tools."):
        return "D_mcp_full_schema"
    if k.startswith("tool_addition.") or k == "deferred_tools_and_mcp_instructions":
        return "C_deferred_names"
    if k == "skill_listing":
        return "B_skill_listing"
    if k in ("instructions", "system.agent_memory_index"):
        return "E_instructions"
    if k == "brief_and_other":
        return "A_hooks_brief_other"
    return "fixed_" + k


def parts_table(rows: list, days: float) -> str:
    """Per start-up bucket: chars/4 re-read on every request, priced at the run's
    dominant model cache-read rate. An ESTIMATE of re-read weight, not a bill: the
    cache write on turn one is not in it."""
    tok: dict = collections.defaultdict(collections.Counter)
    usd: dict = collections.defaultdict(collections.Counter)
    for r in rows:
        if not r["tokens"]:
            continue
        m = max(r["tokens"], key=r["tokens"].get)
        p = price(m)
        cr = p[2] if p else 0.0
        for k, v in r["parts"].items():
            b = bucket(k)
            t = v / 4 * r["requests"]
            tok[b][r["class"]] += t / days
            usd[b][r["class"]] += t * cr / 1e6 / days
    out = ["bucket: Mtok/day re-read, $/day; top classes"]
    for b in sorted(tok):
        top = ", ".join(f"{c} {tok[b][c] / 1e6:.1f}M ${usd[b][c]:.2f}" for c, _ in usd[b].most_common(3))
        out.append(f"{b}: {sum(tok[b].values()) / 1e6:.1f}M tok/day, ${sum(usd[b].values()):.2f}/day; top: {top}")
    return "\n".join(out)


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--since", type=float, default=7, help="days back by request timestamp (default 7)")
    ap.add_argument("--out", help="write one JSON row per transcript to this path")
    ap.add_argument("--class", dest="cls", help="keep only this run type")
    ap.add_argument("--table", action="store_true", help="print the run-type table")
    ap.add_argument("--parts", action="store_true", help="print the per-part start-up table")
    ap.add_argument("--root", default=DEFAULT_ROOT, help="transcript root (default ~/.claude/projects)")
    a = ap.parse_args(argv)
    rows = collect(a.root, a.since, a.cls)
    if a.out:
        with open(a.out, "w") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")
    print(f"rows {len(rows)} since {a.since:g}d", file=sys.stderr)
    if not rows:
        # A mistyped --root/--class must not print a pasteable "$0.00/day" (F4; run_tokens refuses too).
        print("no rows: empty, wrong --root or wrong --class", file=sys.stderr)
        return 1
    if a.table or not a.parts:
        print(run_type_table(rows, a.since))
    if a.parts:
        print(parts_table(rows, a.since))
    return 0


if __name__ == "__main__":
    sys.exit(main())

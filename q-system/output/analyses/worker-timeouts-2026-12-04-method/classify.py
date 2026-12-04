"""Classify each timed-out worker run from its transcript (ASK-6415).

Counts and tool names only. Reads the main transcript plus <stem>/subagents/*.jsonl.
Window W = the last 10 minutes before the kill (the run-duration line's time).

Rule order (first match wins), written before looking at the result table:
 1. WAITING: at the kill the model was not acting. Either its turn had ended
    (a stop_hook_summary with no later tool call) or a non-Agent tool call had been
    pending for >= 5 minutes. Sub-split: "turn ended", "long call: <tool>".
 2. BLOCKED: >= 50% of tool results in W are denials (PreToolUse hook errors or CLI
    permission refusals) and no Edit/Write succeeded in W.
 3. LOOPING: some identical call (same tool + same input) ran >= 3 times in W and no
    Edit/Write succeeded in W.
 4. PRODUCING: anything else (calls kept returning; edits or steady work in W).
"""
import collections
import datetime as dt
import json
import sys
from pathlib import Path

PERM = ("This Bash command contains multiple operations", "This command requires approval",
        "Claude requested permissions", "A variable in this command can't be checked",
        "Quoted text in this command can't be checked", "Contains brace with quote character",
        "This command changes directory before", "A file redirect in this command can't",
        "was blocked")
WRITE_TOOLS = {"Edit", "Write", "NotebookEdit", "MultiEdit"}
WAIT_TOOLS = {"Monitor", "Yield", "TaskOutput", "BashOutput"}


def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def load(path):
    uses, results, stops = {}, {}, []
    for line in Path(path).read_text(errors="replace").splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        if not isinstance(r, dict) or "timestamp" not in r:
            continue
        t = ts(r["timestamp"])
        msg = r.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if r.get("type") == "system" and r.get("subtype") == "stop_hook_summary":
            stops.append(t)
        if not isinstance(content, list):
            continue
        for c in content:
            if not isinstance(c, dict):
                continue
            if r.get("type") == "assistant" and c.get("type") == "tool_use":
                inp = c.get("input") or {}
                uses[c.get("id")] = (t, c.get("name"), json.dumps(inp, sort_keys=True),
                                     bool(inp.get("run_in_background")))
            elif r.get("type") == "user" and c.get("type") == "tool_result":
                b = c.get("content")
                s = b if isinstance(b, str) else json.dumps(b)
                kind = "ok"
                if c.get("is_error"):
                    if s.startswith("PreToolUse:") or "hook error" in s[:60]:
                        kind = "hook"
                    elif any(p in s[:200] for p in PERM):
                        kind = "perm"
                    else:
                        kind = "err"
                results[c.get("tool_use_id")] = (t, kind)
    return uses, results, stops


def classify(o):
    main = Path(o["transcript"])
    kill = ts(o["ts"])
    start = kill - dt.timedelta(seconds=o["secs"])
    w0 = kill - dt.timedelta(minutes=10)
    uses, results, stops = load(main)
    sub = main.with_suffix("") / "subagents"
    nsub = 0
    if sub.is_dir():
        for f in sorted(sub.glob("*.jsonl")):
            nsub += 1
            u, r, _ = load(f)
            uses.update(u)
            results.update(r)
    main_uses, _, _ = load(main)
    first = min([u[0] for u in uses.values()], default=None)
    f = {"issue": o["issue"], "outcome": o["outcome"], "edits10_log": o["edits10"],
         "startup_min": round((first - start).total_seconds() / 60, 1) if first else None,
         "calls_total": len(uses), "subagent_files": nsub,
         "bg_launched": sum(1 for u in uses.values() if u[3] or u[1] in WAIT_TOOLS)}
    win_res = [r for r in results.values() if r[0] >= w0]
    kinds = collections.Counter(k for _, k in win_res)
    f["window_results"] = dict(kinds)
    edits_ok = sum(1 for i, u in uses.items() if u[1] in WRITE_TOOLS and i in results
                   and results[i][0] >= w0 and results[i][1] == "ok")
    f["window_edits_ok"] = edits_ok
    rep = collections.Counter((u[1], u[2]) for u in uses.values() if u[0] >= w0)
    f["window_max_repeat"] = max(rep.values(), default=0)
    f["window_tools"] = dict(collections.Counter(u[1] for u in uses.values() if u[0] >= w0))
    last_main_use = max((u[0] for u in main_uses.values()), default=None)
    turn_ended = bool(stops) and (last_main_use is None or max(stops) > last_main_use)
    # A call the kill interrupted gets its error result stamped AT the kill, so
    # "no result" alone misses it: a result inside the last 60s counts as pending.
    cut = kill - dt.timedelta(seconds=60)
    sub_active = sum(1 for i, r in results.items() if r[0] >= w0 and i not in main_uses)
    pending = [(u[0], u[1], u[3]) for i, u in main_uses.items()
               if (i not in results or results[i][0] >= cut)
               and not (u[1] == "Agent" and sub_active)]
    long_pending = [p for p in pending if (kill - p[0]).total_seconds() >= 180]
    f["sub_results_in_window"] = sub_active
    f["idle_at_kill_min"] = round((kill - max(stops)).total_seconds() / 60, 1) if turn_ended else None
    if turn_ended:
        cls, sub_cls = "waiting", "turn ended, process alive (bg tasks launched: %d)" % f["bg_launched"]
    elif long_pending:
        p = max(long_pending)
        cls, sub_cls = "waiting", "long call: %s%s, %.1f min at kill" % (
            p[1], " (background)" if p[2] else "", (kill - p[0]).total_seconds() / 60)
    elif (n := sum(kinds.values())) and (kinds["hook"] + kinds["perm"]) / n >= 0.5 and edits_ok == 0:
        cls, sub_cls = "blocked", "hook %d, permission %d of %d results" % (kinds["hook"], kinds["perm"], n)
    elif f["window_max_repeat"] >= 3 and edits_ok == 0:
        cls, sub_cls = "looping", "max identical call x%d" % f["window_max_repeat"]
    else:
        cls, sub_cls = "producing", "edits ok in window: %d" % edits_ok
    f["class"], f["detail"] = cls, sub_cls
    return f


if __name__ == "__main__":
    d = json.load(open(sys.argv[1]))
    rows = [classify(o) for o in d]
    json.dump(rows, open(sys.argv[2], "w"), indent=1)
    print(collections.Counter(r["class"] for r in rows))
    for r in rows:
        print(r["issue"], r["class"], "|", r["detail"], "| startup", r["startup_min"], "| win", r["window_results"],
              "| tools", r["window_tools"], "| rep", r["window_max_repeat"], "| subs", r["subagent_files"],
              "|", r["outcome"][:28])

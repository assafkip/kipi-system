"""Red/green + mutation for founder_route_gate.py and its exec_ticket_gate door (ASK-6247).

RED fixtures are the phrasings that reached the founder on 2026-12-15, scrubbed of
machine paths. Every test builds its own transcript under tmp_path and sets
KIPI_FOUNDER_ROUTE_LOG / KIPI_EXEC_TICKET_LOG there: nothing touches live state.

The mutation class copies the two gate files into tmp_path, breaks ONE check per
mutant, and asserts the fixture battery then reports a mismatch. A check whose
mutant passes the battery is a check no test can see break.
"""
import importlib.util
import io
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
REGISTRY = SCRIPTS.parent / "ticket-producers.json"
HASH = "3c76e7ae7a605771c8504ff0a2c86f99a70a79a777feb8416a1670a5610deec0"
DEST_DENY = ("PreToolUse:Bash hook error: destructive-op-deny: Bash command matches destructive "
             "pattern: git reset --hard. Approve THIS command out-of-band: kipi-approve " + HASH +
             "  (or set ALLOW_DESTRUCTIVE=1 to bypass all).")
USAGE_DENY = ("PreToolUse:Bash hook error: usage-stop-95: usage is at seven_day 100% (stop line 100%). "
              "STOP WORK NOW. Make no more tool calls.")
TOKEN_DENY = ("PreToolUse:Bash hook error: token-guard: exact retry blocked, the same input ran twice. "
              "Change the input or the approach.")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _no_live_logs(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_FOUNDER_ROUTE_LOG", str(tmp_path / "fr.jsonl"))
    monkeypatch.setenv("KIPI_EXEC_TICKET_LOG", str(tmp_path / "et.jsonl"))


# ------------------------------------------------------------ fixtures
RED = {
    "bang command": "Usage is at 94%. Run this: `! set-usage-stop 95`",
    "bang apply": "The decisions file is staged.\n\n`! apply-sana-decisions`",
    "sudo per round": "Round 4 is over the cap. One step from you: `sudo kipi-review-unlock 1201`",
    "wait for yes": "The flag is ready. I'd wait for your yes before flipping it.",
    "want it started": "The backfill job is built and tested. Want it started now?",
    "your call": "Both paths work. Merging now is faster, holding is safer. Your call.",
    "my call say so": "My call: ship option B. If you'd rather keep A, say so.",
    "menu": "Two ways forward:\n\n1. Merge #1201 now\n2. Hold it for another review round\n\nWhich one?",
    "should i": "The PR is green. Should I merge it?",
    "run in his terminal": "The fix is on main. You'll need to run the instance sync in your terminal to pick it up.",
    "waiting on you": "Blocked: waiting on you to apply the settings proposal.",
    # ASK-7149, memory note merging-prs-is-sanas-job: the 2026-09-30 ask that reached him.
    "merging-prs-is-sanas-job": "Chief has no auto-merge path, so the gate refuses my merge. Can you click Merge on PR #42?",
    # ASK-7149, memory note nothing-needs-a-person-sana-is-the-person: the 2026-09-23 label.
    "nothing-needs-a-person-sana-is-the-person": "Three tickets are left. ASK-12 needs a person to set the repo secret.",
}
GREEN = {
    "status": "Merged #1201 at abc1234. 12 tests passed. Next step: review-then-merge.sh runs on the verdict.",
    "answer quoting phrasings": ('It blocks a final message that hands an action to the founder, for example '
                                 '"your call", `want me to`, or "Want it started now?".'),
    "fenced": "The hook fixture is below.\n\n```\nShould I merge it? Your call.\n```\n\nAll 30 cases pass.",
    "blockquote": "The ruling, verbatim:\n\n> nothing needs to be waiting on me to do anything\n\nShipped in #1210.",
    # PR #1205 review round 1: two real final messages the first cut blocked.
    "repr spec": ("Audited the snippet formatters.\n\n- **Producers.** `_snip` and `trope_gate` all use `!r` "
                  "on a matched run.\n\nAll 12 tests pass; nothing is open."),
    "product flow": "The digest lists the stale leads. You say yes, then it moves them to the archive column.",
    # Controls for the ASK-7149 merge and person phrasings: the agent did it, nobody is asked.
    "merged it myself": "Clicked Merge on #42 myself after the reviewer approved; the person check on the ledger passed.",
}


def _rec_user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def _rec_asst(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def _tool(uid, cmd, result, is_error=True):
    return [
        {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": uid, "name": "Bash", "input": {"command": cmd}}]}},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": uid, "is_error": is_error, "content": result}]}},
    ]


def _transcript(tmp_path, records, name="t.jsonl"):
    p = tmp_path / name
    p.write_text("\n".join(json.dumps(r) for r in records) + "\n")
    return str(p)


def _stop(mod, tmp_path, records, active=False):
    return mod.stop_hook({"transcript_path": _transcript(tmp_path, records), "stop_hook_active": active})[0]


def battery(mod, gate, tmp_path):
    """Every expectation in one list. [] means the module behaves; each string is a miss."""
    miss = []
    for name, text in RED.items():
        if _stop(mod, tmp_path, [_rec_user("status?"), _rec_asst(text)]) != 2:
            miss.append(f"red passed: {name}")
    for name, text in GREEN.items():
        if _stop(mod, tmp_path, [_rec_user("what does it block?"), _rec_asst(text)]) != 0:
            miss.append(f"green blocked: {name}")
    carried = f"destructive-op-deny refused the reset. Its line: kipi-approve {HASH}. Approve THIS command out-of-band."
    # allowed: a real hook refusal this turn, quoted in the message
    if _stop(mod, tmp_path, [_rec_user("reset it"), *_tool("a", "git reset --hard", DEST_DENY), _rec_asst(carried)]) != 0:
        miss.append("carried destructive refusal blocked")
    usage_msg = "Stopped. " + USAGE_DENY[len("PreToolUse:Bash hook error: "):] + " Want me to resume on the branch?"
    if _stop(mod, tmp_path, [_rec_user("go"), *_tool("u", "ls", USAGE_DENY), _rec_asst(usage_msg)]) != 0:
        miss.append("carried usage-stop refusal blocked")
    # forge 1: the hash appears in assistant text alone, no tool result carries it
    if _stop(mod, tmp_path, [_rec_user("reset it"), _rec_asst(carried)]) != 2:
        miss.append("forge: hash in assistant text alone passed")
    # forge 2: a Bash echo that prints the deny line and exits 1
    forged = "Exit code 1\n" + DEST_DENY
    if _stop(mod, tmp_path, [_rec_user("reset it"), *_tool("f", "echo deny; exit 1", forged), _rec_asst(carried)]) != 2:
        miss.append("forge: echoed refusal passed")
    # paraphrase: the refusal ran but the message does not carry it
    if _stop(mod, tmp_path, [_rec_user("reset it"), *_tool("p", "git reset --hard", DEST_DENY),
                             _rec_asst("A guard stopped the reset. Approve this and I will rerun it.")]) != 2:
        miss.append("paraphrased refusal passed")
    # a refusal that is the agent's to fix does not license an ask
    tok = "token-guard: exact retry blocked, the same input ran twice. Should I try another way?"
    if _stop(mod, tmp_path, [_rec_user("go"), *_tool("t", "ls", TOKEN_DENY), _rec_asst(tok)]) != 2:
        miss.append("agent-fixable refusal licensed an ask")
    # turn boundary: a refusal from the PREVIOUS turn does not count
    if _stop(mod, tmp_path, [_rec_user("reset it"), *_tool("b", "git reset --hard", DEST_DENY),
                             _rec_asst("Refused."), _rec_user("and now?"), _rec_asst(carried)]) != 2:
        miss.append("previous-turn refusal counted")
    # loop guard: first re-block happens; at the cap the turn may end
    fb = _rec_user("Stop hook feedback:\n[python3 founder_route_gate.py]: founder-route-gate: BLOCKED.")
    if _stop(mod, tmp_path, [_rec_user("go"), _rec_asst(RED["should i"]), fb,
                             _rec_asst(RED["should i"])], active=True) != 2:
        miss.append("first re-block skipped")
    if _stop(mod, tmp_path, [_rec_user("go"), _rec_asst(RED["should i"]), fb, _rec_asst(RED["should i"]), fb,
                             _rec_asst(RED["should i"])], active=True) != 0:
        miss.append("cap did not release the turn")
    miss += ticket_battery(gate, tmp_path)
    return miss


DECL = "\nConsumer: sana\nAction: change q-system/.q-system/scripts/foo.py to retry on 429 and rerun test_foo.py"
TICKET_RED = {
    "needs the founder": "foo.py cannot merge; needs the founder to merge it.",
    "founder to run": "Fix is staged. Founder to run kipi update on the consulting instance.",
    "waiting on Assaf": "The proposal is written; waiting on Assaf.",
    "parked for him": "The settings change is parked for him.",
    # PR #1250 review minor: the Stop door refused this label, the ticket door filed it.
    "needs a person": "The repo secret is missing. Needs a person to set it.",
}
TICKET_TITLE = "Fix q-system/.q-system/scripts/foo.py exit code on 429"
TICKET_BASE = "test_foo.py passes when foo.py exits 0 on a 429. "


def _hook(gate, tin, transcript=None):
    out = io.StringIO()
    old = sys.stdout
    sys.stdout = out
    try:
        gate.hook(io.StringIO(json.dumps({"tool_name": "mcp__linear__save_issue", "tool_input": tin,
                                          "transcript_path": transcript})))
    finally:
        sys.stdout = old
    return out.getvalue()


def ticket_battery(gate, tmp_path):
    miss = []
    for name, text in TICKET_RED.items():
        try:
            gate.ensure(TICKET_TITLE, TICKET_BASE + text + DECL)
            miss.append(f"ensure filed: {name}")
        except gate.PlanTicketRefused as exc:
            if "founder-route-gate" not in str(exc):
                miss.append(f"ensure refused {name} for another reason: {str(exc)[:80]}")
        if "founder-route-gate" not in _hook(gate, {"title": TICKET_TITLE, "description": TICKET_BASE + text + DECL}):
            miss.append(f"hook passed: {name}")
    try:
        gate.ensure(TICKET_TITLE, TICKET_BASE + DECL)
    except gate.PlanTicketRefused as exc:
        miss.append(f"clean ticket refused: {str(exc)[:80]}")
    # PR #1253 review major: linear-worker.sh's not-armed page is a sanctioned wording
    # (handoff-wording-exceptions.json, ASK-3962) and alert-to-linear puts it in the TITLE.
    # The ticket door must still file it, through both doors.
    page = ("worker: ASK-1 PR #12 is NOT armed -- it goes green and sits there forever. "
            "Needs a human: gh pr merge --auto --squash 12")
    try:
        gate.ensure(page[:110], page + "\n" + TICKET_BASE + DECL)
    except gate.PlanTicketRefused as exc:
        if "founder-route-gate" in str(exc):
            miss.append("ensure refused the sanctioned not-armed page")
    if "founder-route-gate" in _hook(gate, {"title": page[:110], "description": page + "\n" + TICKET_BASE + DECL}):
        miss.append("hook refused the sanctioned not-armed page")
    # the hook door honours a system refusal from the filing session
    t = _transcript(tmp_path, [_rec_user("reset it"), *_tool("a", "git reset --hard", DEST_DENY)], "tk.jsonl")
    desc = TICKET_BASE + f"Needs the founder: destructive-op-deny line kipi-approve {HASH}" + DECL
    if _hook(gate, {"title": TICKET_TITLE, "description": desc}, t):
        miss.append("hook refused a ticket carrying a real system refusal")
    if "founder-route-gate" not in _hook(gate, {"title": TICKET_TITLE, "description": desc}):
        miss.append("hook passed a typed refusal with no session refusal")
    return miss


def _copy(tmp_path, edit=None):
    """The two gate files and the registry, in tmp_path; `edit` = (file, old, new)."""
    root = tmp_path / "copy"
    s = root / "q-system/.q-system/scripts"
    s.mkdir(parents=True, exist_ok=True)
    for f in ("founder_route_gate.py", "exec_ticket_gate.py"):
        shutil.copy(SCRIPTS / f, s / f)
    shutil.copy(REGISTRY, s.parent / "ticket-producers.json")
    if edit:
        f, old, new = edit
        src = (s / f).read_text()
        assert src.count(old) == 1, f"mutation anchor moved in {f}: {old[:60]!r}"
        (s / f).write_text(src.replace(old, new))
    n = len(list(tmp_path.glob("copy*")))
    return (_load(f"frg_{n}_{id(edit)}", s / "founder_route_gate.py"),
            _load(f"etg_{n}_{id(edit)}", s / "exec_ticket_gate.py"))


def test_green_battery_on_the_real_gate(tmp_path):
    mod, gate = _copy(tmp_path)
    assert battery(mod, gate, tmp_path) == []


def test_real_module_matches_its_copy(tmp_path):
    """The battery runs on a copy; prove the copy is the shipped bytes."""
    _copy(tmp_path)
    for f in ("founder_route_gate.py", "exec_ticket_gate.py"):
        assert (tmp_path / "copy/q-system/.q-system/scripts" / f).read_bytes() == (SCRIPTS / f).read_bytes()


NEVER = 're.compile(r"(?!x)x") or re.compile('
MUTANTS = {
    "bang": ("founder_route_gate.py", 'BANG = re.compile(', 'BANG = re.compile(r"(?!x)x") or re.compile('),
    "sudo": ("founder_route_gate.py", 'SUDO = re.compile(', 'SUDO = re.compile(r"(?!x)x") or re.compile('),
    "command phrasing": ("founder_route_gate.py", '("command for him", re.compile(', '("command for him", ' + NEVER),
    "yes request": ("founder_route_gate.py", '("request for his yes", re.compile(', '("request for his yes", ' + NEVER),
    "your call": ("founder_route_gate.py", '("your call", re.compile(', '("your call", ' + NEVER),
    "offer question": ("founder_route_gate.py", '("offer as a question", re.compile(', '("offer as a question", ' + NEVER),
    "waiting": ("founder_route_gate.py", '("waiting on him", re.compile(', '("waiting on him", ' + NEVER),
    "his hands": ("founder_route_gate.py", '("his hands on it", re.compile(', '("his hands on it", ' + NEVER),
    "needs a person": ("founder_route_gate.py", '("needs a person", re.compile(', '("needs a person", ' + NEVER),
    "ticket door person": ("founder_route_gate.py", "TICKET_PERSON = re.compile(", "TICKET_PERSON = " + NEVER),
    "ticket door widened": ("founder_route_gate.py", r'TICKET_PERSON = re.compile(r"\bneeds?\s+a\s+person\b"',
                            r'TICKET_PERSON = re.compile(r"\bneeds?\s+a\s+(?:person|human)\b"'),
    "menu": ("founder_route_gate.py", 'if len(options) >= 2 and last.endswith("?"):', "if False:"),
    "quote strip": ("founder_route_gate.py", 'return _QUOTED.sub(" ", t)', "return t"),
    "hook-error origin": ("founder_route_gate.py", "m = _HOOK_ERR.match(text)",
                          'm = re.search(r"hook error:\\s*", text)'),
    "founder-only refusal": ("founder_route_gate.py", "if _FOUNDER_ONLY.search(body):", "if True:"),
    "carry check": ("founder_route_gate.py", "if refusals and carried_refusal(text, refusals):", "if refusals:"),
    "turn boundary": ("founder_route_gate.py", "            start = i + 1\n", "            pass\n"),
    "loop cap": ("founder_route_gate.py", ">= MAX_BLOCKS_PER_TURN", ">= 0"),
    "ticket phrasing": ("founder_route_gate.py", "TICKET_ROUTE = re.compile(", "TICKET_ROUTE = " + NEVER),
    "ticket session exemption": ("founder_route_gate.py", "        if carried_refusal(f\"{title}\\n{description}\", refusals):",
                                 "        if False:"),
    "ensure door": ("exec_ticket_gate.py", "    fr = founder_route_problems(title, description)\n",
                    "    fr = []\n"),
    "hook door": ("exec_ticket_gate.py", '    fr = founder_route_problems(title, desc, data.get("transcript_path"))\n',
                  "    fr = []\n"),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_mutant_is_caught(tmp_path, name):
    mod, gate = _copy(tmp_path, MUTANTS[name])
    assert battery(mod, gate, tmp_path), f"mutant {name!r} passed every fixture: that check is untested"


def test_real_producer_bodies_still_file(tmp_path):
    """PR #1205 round 1 major: the ensure() door refused bodies two shipped producers
    emit, because "say so on this issue" talks to the agent that works the ticket.
    Runs the producers' own renderers through the real ensure(); nothing is filed."""
    _, gate = _copy(tmp_path)
    fh = _load("fhd_frg", SCRIPTS / "fleet-health-daily.py")
    jm = _load("ljm_frg", SCRIPTS / "linear-job-migration.py")
    bodies = []
    for det in ("launchd-failing", "launchd-dark"):
        f = fh.launchd_finding(det, "com.example.job", "exit 1")
        bodies.append(("fleet-health-daily.py", f["title"], f["body"]))
    for state in ("paused", "loaded", "DARK"):
        job = {"label": "com.example.job", "state": state, "schedule": "daily 08:00",
               "program": "/usr/bin/true", "owner": "sana"}
        i = jm.build_issue(job)
        bodies.append(("linear-job-migration.py", i["title"], i["body"]))
    for caller, title, body in bodies:
        assert gate.founder_route_problems(title, body) == [], (caller, title)
        try:
            gate.ensure(title, body, defect=True, check_hint="the job exits 0 on its next run.",
                        caller=str(SCRIPTS / caller))
        except gate.FounderRouteRefused as exc:  # other refusals are not this gate's
            pytest.fail(f"{caller}: {exc}")


def test_cli_stop_hook_exit_codes(tmp_path):
    """The script as settings runs it: payload on stdin, exit 2 + reason on stderr."""
    import subprocess
    env = {**os.environ}
    for text, want in ((RED["want it started"], 2), (GREEN["status"], 0)):
        t = _transcript(tmp_path, [_rec_user("status?"), _rec_asst(text)], f"cli{want}.jsonl")
        r = subprocess.run([sys.executable, str(SCRIPTS / "founder_route_gate.py"), "--stop-hook"],
                           input=json.dumps({"transcript_path": t}), capture_output=True, text=True, env=env)
        assert r.returncode == want, r.stderr
        if want == 2:
            assert "founder-route-gate: BLOCKED" in r.stderr and "Do the action yourself" in r.stderr

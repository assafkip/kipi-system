#!/usr/bin/env python3
"""memory_triage.py sorts rule notes into five classes and the sweep honours it (ASK-6627).

Founder 2026-12-15: "Memory notes are useless. They should be enforced in code."
RED CASE: the sweep counted 1,379 rule notes and could not tell a standing rule
from a shipped-feature log or a ruling the founder already reversed. The
triage names the class with its evidence; the sweep stops counting HISTORY and
SUPERSEDED, bound to the note's sha.

Fixtures live in temp dirs with a temp HOME; no machine path is read or written.
Mutation: each mutant breaks one clause in a COPY and the suite must go red.
Run: python3 test_memory_triage.py
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ["memory_triage.py", "capability-claim-lint.py", "memory_conventions.py"]
FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def note(name, typ="feedback", body="Never push on Fridays.", desc="d", held=None):
    h = f"held_by: {held}\n" if held else ""
    return (f"---\nname: {name}\ndescription: {desc}\nmetadata:\n  type: {typ}\n---\n{body}\n{h}")


NOTES = {
    # name -> (text, expected class)
    "feedback_fridays-push-ban.md": (note("fridays-push-ban"), "ACTIVE-UNENFORCED"),
    "feedback_held-by-hook.md": (note("held-by-hook", held="scripts/enf_hook.py"), "HELD"),
    "feedback_old-pricing-rule.md": (
        note("old-pricing-rule", desc="SUPERSEDED 2026-12-03 by RULE-2026-12-03-A: hourly is back"),
        "SUPERSEDED"),
    "feedback_lane-h-buyers.md": (note("lane-h-buyers"), "SUPERSEDED"),
    # Review #1241: the in-note marker counts only with a successor that exists.
    "feedback_bare-retired-word.md": (note("bare-retired-word", desc="RETIRED, not used now"),
                                      "ACTIVE-UNENFORCED"),
    "feedback_successor-nowhere.md": (
        note("successor-nowhere", desc="SUPERSEDED by RULE-2099-01-01-NOPE"), "ACTIVE-UNENFORCED"),
    "feedback_successor-is-a-note.md": (
        note("successor-is-a-note", desc="SUPERSEDED by [[lane-h-buyers]]"), "SUPERSEDED"),
    "feedback_client-repos-are-off-limits.md": (note("client-repos-are-off-limits"), "SUPERSEDED"),
    "feedback_cold-outreach-banned.md": (
        note("cold-outreach-banned", body="Never cold email. RULE-2026-10-23-B."), "SUPERSEDED"),
    "feedback_focus-gate-critical.md": (
        note("focus-gate-critical", body="Never start a non-critical ticket. RULE-2026-11-24-FOCUS"),
        "ENFORCED-ELSEWHERE"),
    "feedback_named-by-a-guard-hook.md": (note("named-by-a-guard-hook"), "ENFORCED-ELSEWHERE"),
    "feedback_quoted-only-lesson.md": (
        note("quoted-only-lesson", body='He said "never ship it" once.'), "ACTIVE-UNENFORCED"),
    "project_parity-port-shipped.md": (
        note("parity-port-shipped", typ="project", desc="Parity port shipped 2026-06-20",
             body="Never two sessions on one repo."), "HISTORY"),
    "project_audit-of-reddit-transport.md": (
        note("audit-of-reddit-transport", typ="project", desc="Reddit transport audit",
             body="Always use the one transport."), "ACTIVE-UNENFORCED"),
    "reference_quoted-error-text.md": (
        note("quoted-error-text", typ="reference", desc="HTTP 422 means slow down",
             body='The server says "never retry this request" on a 422.'), "HISTORY"),
    "reference_rule-in-description.md": (
        note("rule-in-description", typ="reference", desc="Never probe the DB mid-run",
             body='It said "x" here.'), "ACTIVE-UNENFORCED"),
    "topics_index-of-links.md": (
        note("topics-index-of-links", typ="reference",
             body="- [A](a.md): never this\n- [B](b.md)\n- [C](c.md)"), "HISTORY"),
}


def make_world() -> tuple[Path, Path, Path]:
    """(home, repo root, memory dir) with rule text and code that the notes point at."""
    home = Path(tempfile.mkdtemp(prefix="mtr-home-"))
    root = Path(tempfile.mkdtemp(prefix="mtr-root-"))
    mem = home / ".claude/projects/p/memory"
    mem.mkdir(parents=True)
    for k, (t, _) in NOTES.items():
        (mem / k).write_text(t)
    (mem / "MEMORY.md").write_text(
        "- Buyers: [lane h](feedback_lane-h-buyers.md), [fridays](feedback_fridays-push-ban.md) "
        "SUPERSEDED 2026-12-10 (RULE-2026-12-10-RONNY): lane h\n")
    rules = home / ".claude/rules"
    rules.mkdir(parents=True)
    (rules / "dispatch.md").write_text(
        "# Dispatch\n\nThis supersedes the 2026-08-13 ruling. Anything that still cites it is stale,\n"
        "including the memory note \"client-repos-are-off-limits\".\n\n"
        "RULE-2026-10-30-A reverses RULE-2026-10-23-B for victims only.\n\n"
        "# Pricing\n\nRULE-2026-12-03-A: hourly is back.\n")
    (rules / "focus.md").write_text(
        "# Focus\n\nRule-ID: RULE-2026-11-24-FOCUS\nEnforced by: ~/.config/kipi/focus-gate/focus_gate.py\n")
    gate = home / ".config/kipi/focus-gate"
    gate.mkdir(parents=True)
    (gate / "focus_gate.py").write_text("RULE = 'RULE-2026-11-24-FOCUS'\n")
    (home / ".claude/hooks").mkdir(parents=True)
    (home / ".claude/hooks/guard.py").write_text("# holds named-by-a-guard-hook\n")
    scratch = home / ".config/kipi/run-scratch"
    scratch.mkdir(parents=True)
    (scratch / "x.py").write_text("# fridays-push-ban\n")  # scratch is not an enforcer
    s = root / "scripts"
    s.mkdir()
    (s / "enf_hook.py").write_text("# enforces held-by-hook\n")
    (root / "settings-template.json").write_text(json.dumps(
        {"hooks": {"PreToolUse": [{"hooks": [{"type": "command",
                                              "command": "python3 scripts/enf_hook.py"}]}]}}))
    (root / ".claude").mkdir()
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=False)
    return home, root, mem


def run_triage(d: Path, home: Path, root: Path, mem: Path, out: Path):
    return subprocess.run([sys.executable, str(d / "memory_triage.py"), "--glob", str(mem / "*.md"),
                           "--root", str(root), "--home", str(home), "--out", str(out)],
                          capture_output=True, text=True, check=False,
                          env=dict(os.environ, HOME=str(home), CLAUDE_PROJECT_DIR=str(root)))


def run_sweep(d: Path, home: Path, root: Path, mem: Path, sidecar: Path) -> dict:
    r = subprocess.run([sys.executable, str(d / "capability-claim-lint.py"), "--memory-sweep",
                        "--json", "--glob", str(mem / "*.md"), "--root", str(root)],
                       capture_output=True, text=True, check=False,
                       env=dict(os.environ, HOME=str(home), KIPI_MEMORY_TRIAGE=str(sidecar)))
    return json.loads(r.stdout)


def cases(d: Path) -> list[str]:
    bad: list[str] = []
    home, root, mem = make_world()
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in mem.iterdir()}
    out = home / "state/memory-triage.json"
    r = run_triage(d, home, root, mem, out)
    if r.returncode != 0 or not out.is_file():
        return [f"triage ran ({r.stderr[-300:]})"]
    data = json.loads(out.read_text())
    got = {Path(n["note"]).name: n for n in data["notes"]}
    for k, (_, want) in NOTES.items():
        cls = got.get(k, {}).get("class")
        if cls != want:
            bad.append(f"{k}: {cls} != {want}")
    if got.get("feedback_old-pricing-rule.md", {}).get("superseded_by") != "RULE-2026-12-03-A":
        bad.append("superseded note names its successor")
    if got.get("feedback_cold-outreach-banned.md", {}).get("superseded_by") != "RULE-2026-10-30-A":
        bad.append("reversed Rule-ID names the new rule")
    e = got.get("feedback_focus-gate-critical.md", {})
    if (e.get("rule_id") != "RULE-2026-11-24-FOCUS" or not str(e.get("enforcer", "")).endswith("focus_gate.py")
            or not str(e.get("rule_file", "")).endswith("focus.md")):
        bad.append("enforced-elsewhere names Rule-ID and enforcer")
    if data.get("model_calls") != 0 or sum(data["counts"].values()) != len(data["notes"]):
        bad.append("counts add up, zero model calls")
    after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in mem.iterdir()}
    if before != after:
        bad.append("triage is read-only on notes")

    # The sweep: HISTORY and SUPERSEDED leave the count while their sha holds.
    base = run_sweep(d, home, root, mem, home / "no-sidecar.json")
    rep = run_sweep(d, home, root, mem, out)
    drop = sum(1 for _, w in NOTES.values() if w in ("HISTORY", "SUPERSEDED"))
    if rep.get("triaged_out") != drop or rep["state_a_rule"] != base["state_a_rule"] - drop:
        bad.append(f"sweep drops {drop} triaged notes (got {rep.get('triaged_out')})")
    (mem / "project_parity-port-shipped.md").write_text(
        NOTES["project_parity-port-shipped.md"][0] + "edited\n")
    rep2 = run_sweep(d, home, root, mem, out)
    if rep2.get("triaged_out") != drop - 1:
        bad.append("an edited note is counted again")
    out.write_text("{not json")
    rep3 = run_sweep(d, home, root, mem, out)
    if rep3.get("triaged_out") != 0:
        bad.append("a broken sidecar drops nothing")
    return bad


MUTANTS = [
    ("in-note SUPERSEDED marker ignored", "    m = IN_NOTE_SUP.search(head)\n", "    m = None\n", "memory_triage.py"),
    ("in-note marker trusts any successor", "        if ref and corpus.successor_exists(ref.group(0), path):",
     "        if True:", "memory_triage.py"),
    ("unknown Rule-ID successor accepted", "            return ref in self._rule_text", "            return True",
     "memory_triage.py"),
    ("MEMORY.md index marker ignored", "    hit = corpus.index_sup.get(row[\"note\"])\n",
     "    hit = None\n", "memory_triage.py"),
    ("rule-text supersession ignored", "    hit = corpus.superseded_in_rule_text(slugs, path)\n",
     "    hit = None\n", "memory_triage.py"),
    ("Rule-ID reversal ignored", "    live = [r for r in rids if r not in corpus.reversed]",
     "    live = list(rids)", "memory_triage.py"),
    ("MEMORY.md paragraphs used for supersession", "            if f.name == \"MEMORY.md\":\n                continue\n",
     "", "memory_triage.py"),
    ("Enforced-by section ignored", "        if r in corpus.enforced:", "        if False:", "memory_triage.py"),
    ("code-file naming ignored", "        return self._token_file.get(token)", "        return None",
     "memory_triage.py"),
    ("scratch dirs count as enforcers", "                dn[:] = [x for x in dn if GATE_HOME.search(x)]",
     "                pass", "memory_triage.py"),
    ("feedback notes can be HISTORY", "    if row[\"type\"] != \"feedback\":", "    if True:", "memory_triage.py"),
    ("description not checked for rule words", "    b = description + \"\\n\" + _body(text)",
     "    b = _body(text)", "memory_triage.py"),
    ("event words widened to audit", "r\"snapshot|as of 20\\d\\d|census|", "r\"audit|snapshot|as of 20\\d\\d|census|",
     "memory_triage.py"),
    ("index notes not recognised", "    if lines and linked / len(lines) >= 0.7:", "    if False:", "memory_triage.py"),
    ("held_by pass ignored", "    if lint.rule_note_verdict(text, holders, path) is None:", "    if False:",
     "memory_triage.py"),
    ("sweep ignores the sha binding", "        if drops.get(os.path.realpath(f)) == _sha(text):",
     "        if os.path.realpath(f) in drops:", "capability-claim-lint.py"),
    ("sweep drops every class", "                if isinstance(r, dict) and r.get(\"class\") in (\"HISTORY\", \"SUPERSEDED\")",
     "                if isinstance(r, dict)", "capability-claim-lint.py"),
]


def copy_dir() -> Path:
    d = Path(tempfile.mkdtemp(prefix="mtr-code-"))
    for f in FILES:
        shutil.copy(HERE / f, d / f)
    return d


if __name__ == "__main__":
    wrong = cases(copy_dir())
    check("real triage: every class, evidence and sweep case behaves", not wrong, wrong)
    for name, old, new, fname in MUTANTS:
        d = copy_dir()
        p = d / fname
        src = p.read_text()
        if old not in src:  # a no-op mutant proves nothing
            check(f"mutant target present: {name}", False)
            continue
        p.write_text(src.replace(old, new, 1))
        check(f"mutant killed: {name}", bool(cases(d)))
    print(f"{len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)

#!/usr/bin/env python3
"""A memory note that states a rule is held by code (ASK-6247).

Founder 2026-12-15: "Memory notes are useless. They should be enforced in code."
RED CASE: two feedback notes stating standing rules passed the validator with
`kind: observation`. That tag is now valid only for a note that states no rule.
A rule note needs `held_by:` naming executable code that is wired and that
mentions the note's name or rule id.

Fixtures are built in temp dirs with a temp HOME; no machine path is read.
Mutation: each mutant below breaks one clause in a COPY of the lint and the
suite must go red on it. A mutant that survives means a clause has no test.
Run: python3 test_memory_rule_enforcement.py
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
FILES = ["memory-confidence-validator.py", "capability-claim-lint.py", "memory_conventions.py"]
FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        FAILS.append(name)
        if detail:
            print("    " + str(detail)[:800])


def make_root() -> Path:
    root = Path(tempfile.mkdtemp(prefix="mre-root-"))
    cfg = root / ".claude"
    cfg.mkdir()
    # The one config the lint reads for "wired": names the hooks, the test, the doc.
    (cfg / "settings.json").write_text(json.dumps({"hooks": {"x": [
        "python3 scripts/enf_hook.py", "python3 scripts/enf_noref.py",
        "python3 scripts/enf_ruleid.py", "cat scripts/notes.md",
        "python3 tests/test_ref.py"]}}))
    s = root / "scripts"
    s.mkdir()
    (s / "enf_hook.py").write_text("# enforces fridays-push-ban\nimport sys\nsys.exit(0)\n")
    (s / "enf_noref.py").write_text("import sys\nsys.exit(0)\n")
    (s / "enf_unwired.py").write_text("# enforces fridays-push-ban\n")
    (s / "enf_ruleid.py").write_text("# RULE-2026-12-15-FIX\nimport sys\n")
    (s / "notes.md").write_text("fridays-push-ban is enforced somewhere\n")
    t = root / "tests"
    t.mkdir()
    (t / "test_ref.py").write_text("# fridays-push-ban\ndef test_it():\n    assert True\n")
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=False)
    return root


def note(held=None, typ="feedback", body="Never push on Fridays.", extra=""):
    h = f"held_by: {held}\n" if held else ""
    return (f"---\nname: fridays-push-ban\ndescription: d\nmetadata:\n  type: {typ}\n---\n"
            f"{body}\n{h}{extra}")


def validate(lintdir: Path, home: Path, root: Path, fname: str, text: str) -> int:
    p = home / ".claude/projects/p/memory" / fname
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    env = dict(os.environ, HOME=str(home), CLAUDE_PROJECT_DIR=str(root))
    r = subprocess.run([sys.executable, str(lintdir / "memory-confidence-validator.py")],
                       input=json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(p)}}),
                       env=env, capture_output=True, text=True, check=False)
    return r.returncode


def cases(lintdir: Path) -> list[str]:
    """Names of the cases that behaved wrongly against the lint in lintdir."""
    bad: list[str] = []
    home = Path(tempfile.mkdtemp(prefix="mre-home-"))
    root = make_root()
    n = [0]

    def expect(name, rc, text):
        n[0] += 1
        if validate(lintdir, home, root, f"feedback_c{n[0]}.md", text) != rc:
            bad.append(name)

    expect("feedback + observation refused", 2, note(extra="kind: observation\n"))
    expect("never-note of any type + observation refused", 2,
           note(typ="project", extra="kind: observation\n"))
    expect("feedback with no rule words + observation refused", 2,
           note(body="The deploy took 4 minutes.", extra="kind: observation\n"))
    expect("non-rule project note + observation passes", 0,
           note(typ="project", body="The deploy took 4 minutes.", extra="kind: observation\n"))
    expect("rule note + ticket+expires refused", 2,
           note(extra="ticket: ASK-1 expires: 2999-01-01\n"))
    expect("do-not counts as a rule word", 2, note(typ="project", body="Do not push on Fridays."))
    expect("held_by wired hook naming the note passes", 0, note(held="scripts/enf_hook.py"))
    expect("held_by that never mentions the note refused", 2, note(held="scripts/enf_noref.py"))
    expect("held_by unwired script refused", 2, note(held="scripts/enf_unwired.py"))
    expect("held_by missing file refused", 2, note(held="scripts/nope.py"))
    expect("held_by wired non-code file refused", 2, note(held="scripts/notes.md"))
    expect("rule id backreference passes", 0,
           note(held="scripts/enf_ruleid.py", extra="Rule-ID: RULE-2026-12-15-FIX\n"))
    expect("held_by wired test naming the note passes", 0, note(held="tests/test_ref.py"))
    return bad


def agent_cases(lintdir: Path) -> list[str]:
    """~/.claude/agent-memory/<agent>/ notes get the same rule check, with their own
    content-hash grandfathering (sp-8e2df48e). Temp HOME; old notes exist BEFORE the
    first hook call, as the 475 real ones did."""
    bad: list[str] = []
    home = Path(tempfile.mkdtemp(prefix="mre-ahome-"))
    root = make_root()
    d = home / ".claude/agent-memory/sana"
    d.mkdir(parents=True)
    old_a, old_b = d / "feedback_old_a.md", d / "feedback_old_b.md"
    old_a.write_text(note())
    old_b.write_text(note())
    env = dict(os.environ, HOME=str(home), CLAUDE_PROJECT_DIR=str(root))
    env.pop("KIPI_AGENT_MEMORY_CLAIM_BASELINE", None)
    env.pop("KIPI_MEMORY_CLAIM_BASELINE", None)

    def run(p: Path) -> int:
        r = subprocess.run([sys.executable, str(lintdir / "memory-confidence-validator.py")],
                           input=json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(p)}}),
                           env=env, capture_output=True, text=True, check=False)
        return r.returncode

    def expect(name, rc, p, text=None):
        if text is not None:
            p.write_text(text)
        if run(p) != rc:
            bad.append(name)

    expect("agent: new rule note with no held_by refused", 2, d / "feedback_new.md", note())
    expect("agent: old rule note, unchanged, grandfathered", 0, old_a)
    expect("agent: old rule note, edited, refused", 2, old_b, note(extra="edited\n"))
    expect("agent: new rule note held by wired code passes", 0, d / "feedback_held.md",
           note(held="scripts/enf_hook.py"))
    expect("agent: new non-rule note passes", 0, d / "project_plain.md",
           note(typ="project", body="Took 4 minutes."))
    expect("agent: MEMORY.md index is not a note", 0, d / "MEMORY.md", "# index\nNever edit this.\n")
    return bad


def sweep_case(lintdir: Path) -> list[str]:
    bad: list[str] = []
    root = make_root()
    d = Path(tempfile.mkdtemp(prefix="mre-sweep-")) / "memory"
    d.mkdir()
    files = {
        "MEMORY.md": "# index\nNever edit this.\n",
        "feedback_held.md": note(held="scripts/enf_hook.py"),
        "feedback_obs.md": note(extra="kind: observation\n"),
        "feedback_bare.md": note(),
        "project_plain.md": note(typ="project", body="Took 4 minutes."),
    }
    for k, t in files.items():
        (d / k).write_text(t)
    before = {k: hashlib.sha256((d / k).read_bytes()).hexdigest() for k in files}
    r = subprocess.run([sys.executable, str(lintdir / "capability-claim-lint.py"), "--memory-sweep",
                        "--glob", str(d / "*.md"), "--root", str(root)],
                       capture_output=True, text=True, check=False,
                       env=dict(os.environ, HOME=tempfile.mkdtemp(prefix="mre-h-")))
    out = r.stdout
    if r.returncode != 0:
        bad.append("sweep exits 0")
    if "4 notes, 3 state a rule, 1 held by wired code, 2 unheld" not in out:
        bad.append("sweep counts")
    if "feedback_obs.md" not in out or "feedback_bare.md" not in out:
        bad.append("sweep names the unheld notes")
    if "feedback_held.md" in out or "project_plain.md" in out or "MEMORY.md" in out:
        bad.append("sweep lists only unheld rule notes")
    after = {k: hashlib.sha256((d / k).read_bytes()).hexdigest() for k in files}
    if before != after:
        bad.append("sweep is read-only")
    return bad


MUTANTS = [
    ("observation passes a rule again",
     "    if not note_states_rule(text):\n        return None\n",
     "    if not note_states_rule(text) or OBSERVATION_RE.search(text):\n        return None\n"),
    ("feedback type no longer a rule", "FEEDBACK_TYPE_RE.search(_front(text)) or ", ""),
    ("do-not no longer a rule word", r"|do\s+not|", "|"),
    ("held_by not required",
     "    if not m:\n        return (\"the note states a rule",
     "    if not m:\n        return None\n        return (\"the note states a rule"),
    ("exec-code check dropped",
     "if held is None or not (held.suffix in EXEC_EXT or os.access(held, os.X_OK)):",
     "if held is None:"),
    ("back-reference check dropped", "if not any(n in src for n in names):", "if False:"),
    ("holder_ok (wired) result ignored",
     "    if not ok:\n        return why\n    held = h.resolve",
     "    held = h.resolve"),
    ("sweep treats observation notes as held",
     "        why = rule_note_verdict(text, h, f)\n        if why:",
     "        why = rule_note_verdict(text, h, f)\n        if why and 'kind: observation' not in text:"),
]


# (name, old, new, file) mutants for the agent-memory clause.
AGENT_MUTANTS = [
    ("agent notes judged against the projects baseline",
     "base = memory_baseline(exclude=path, agent=is_agent_memory(path))",
     "base = memory_baseline(exclude=path, agent=False)", "capability-claim-lint.py"),
    ("agent notes never grandfathered",
     "        if base.get(os.path.realpath(path)) == _sha(text):",
     "        if False:", "capability-claim-lint.py"),
    ("agent notes out of the validator's scope",
     "    return (\"/.claude/agent-memory/\" in norm and norm.endswith(\".md\")",
     "    return (False and norm.endswith(\".md\")", "memory-confidence-validator.py"),
    # No mutant for the MEMORY.md exclusion inside agent_note_in_scope: main() routes
    # the index through agent_index_in_scope first and exits, so that clause is a
    # belt-and-braces duplicate and its mutant is equivalent (it survived on purpose).
]


def mutated_dir(old: str, new: str, fname: str = "capability-claim-lint.py") -> Path:
    d = Path(tempfile.mkdtemp(prefix="mre-mut-"))
    for f in FILES:
        shutil.copy(HERE / f, d / f)
    p = d / fname
    src = p.read_text()
    assert old in src, f"mutant target not found: {old[:40]!r}"  # a no-op mutant proves nothing
    p.write_text(src.replace(old, new, 1))
    return d


if __name__ == "__main__":
    good = Path(tempfile.mkdtemp(prefix="mre-good-"))
    for f in FILES:
        shutil.copy(HERE / f, good / f)
    wrong = cases(good)
    check("real lint: every validator case behaves", not wrong, wrong)
    wrong = sweep_case(good)
    check("real lint: sweep is read-only and counts right", not wrong, wrong)
    for name, old, new in MUTANTS:
        d = mutated_dir(old, new)
        killed = bool(cases(d) or sweep_case(d))
        check(f"mutant killed: {name}", killed)
    wrong = agent_cases(good)
    check("real lint: agent-memory notes are checked and grandfathered", not wrong, wrong)
    for name, old, new, fname in AGENT_MUTANTS:
        d = mutated_dir(old, new, fname)
        check(f"mutant killed: {name}", bool(agent_cases(d)))
    print(f"{len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)

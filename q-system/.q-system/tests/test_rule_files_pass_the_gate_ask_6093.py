"""ASK-6093: every rule file in this repo passes the rule gate BEFORE it merges.

The scar. PR #1036 changed one line of CLAUDE.md's "## Commands" with no Rule-ID and merged
with six green checks. The gate on the laptop reverts such a section after every tool call,
so the shared checkout was left dirty and stopped following origin/main for two weeks. The
gate's source is in this repo and nothing in CI ran it on the repo's own rule files.

HOW IT JUDGES. failing() is the gate's own function, on every tracked rule file and its
@imports, with the semantics of a MAIN checkout: no worktree baseline, because after the
merge there is none. rule-section-debt.json stands in for the install baseline, which is a
private file CI does not have: it holds the hashes of the sections that were already here,
without an enforcer, on 2026-12-22. Editing one of those sections changes its hash, so it
needs a Rule-ID like any new one.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
DEBT = REPO / "q-system" / ".q-system" / "rule-section-debt.json"
# The debt only shrinks. Adding a hash is how this check would be switched off, so the
# number is written twice. Lower it when a section gains an enforcer.
DEBT_MAX = 206
# Enforcers are often written with the laptop path of this same repo.
SELF = "~/projects/kipi-system/"


@pytest.fixture(scope="module")
def gate():
    spec = importlib.util.spec_from_file_location("rule_gate_src", REPO / "gates/rule-gate/rule_gate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.worktree_baseline = lambda path: ([], set())
    if str(REPO).startswith(mod.TEMP_PREFIXES):  # a clone in a temp folder is still this repo
        mod.TEMP_PREFIXES = ("/nonexistent/",)
    return mod


def judge(gate, path: Path, text: str, debt) -> list:
    here = {gate.shash(h, b.replace(SELF, "")): [h, b.replace(SELF, "")]
            for h, b in gate.sections(text) if gate.shash(h, b) in debt}
    return gate.failing(str(path), text.replace(SELF, ""), here, {})


def rule_files(gate) -> list[Path]:
    # Spelled `git ls-files` so change-size.py knows this test scans the tree and runs it on
    # every PR. Undeclared or unrecognised, it would run at night, after the merge.
    out = subprocess.run("git ls-files -z".split(), cwd=REPO, capture_output=True, text=True,
                         check=True).stdout
    files = {str(REPO / p) for p in out.split("\0") if p and gate.is_rule_path(str(REPO / p))}
    for f in sorted(files):
        gate.imports_of(f, gate.read_text(f), 5, files)
    return [Path(f) for f in sorted(files) if os.path.isfile(f)]


def test_every_rule_section_is_debt_or_has_a_wired_enforcer(gate):
    debt = json.loads(DEBT.read_text())["sections"]
    files = rule_files(gate)
    assert len(files) > 20, "found almost no rule files; this would pass by reading nothing"
    bad = [f"{f.relative_to(REPO)} | {h} | {w}" for f in files for h, w in judge(gate, f, gate.read_text(str(f)), debt)]
    assert bad == [], "the rule gate will revert these in every main checkout after merge"


def reused_ids(gate, old: dict, new: dict, tmp: Path) -> list:
    """What the gate refuses in `new` while a second checkout still holds `old`."""
    copies = []
    for rel, text in old.items():
        (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp / rel).write_text(text.replace(SELF, ""))
        copies.append(str(tmp / rel))
    owned = gate.id_index(copies)
    return [f"{rel} | {why}" for rel, text in new.items()
            for _, why in gate.failing(str(REPO / rel), text.replace(SELF, ""), {}, owned)
            if "already belongs to" in why]


def test_a_changed_rule_text_takes_a_new_id(gate, tmp_path):
    """Scar 2026-12-24, PR #1620: the text changed and the id stayed. A session in
    .claude/worktrees/<x> sees that tree's old copy AND the shared checkout's new one, two
    texts under one id, so the gate removed the merged rule after every tool call and the
    integrity tripwire put it back. Every other test here judges one checkout alone."""
    def git(*a):
        return subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True)
    base = git("merge-base", "origin/main", "HEAD")
    assert base.returncode == 0, "no origin/main to compare with: " + base.stderr
    old, new = {}, {}
    for f in rule_files(gate):
        rel = str(f.relative_to(REPO))
        was = git("show", f"{base.stdout.strip()}:{rel}")
        if was.returncode == 0 and was.stdout != f.read_text():
            old[rel], new[rel] = was.stdout, f.read_text()
    assert reused_ids(gate, old, new, tmp_path) == [], (
        "give the changed section a new Rule-ID and add it to its enforcers, next to the old "
        "one, which copies that are not synced yet still name")


def test_NEGATIVE_the_PR_1620_change_is_refused(gate, tmp_path):
    rel = ".claude/rules/ticket-needs-consumer.md"
    old = (REPO / rel).read_text()
    changed = old.replace("never filed", "not filed")
    assert changed != old
    assert len(reused_ids(gate, {rel: old}, {rel: changed}, tmp_path)) == 1
    assert reused_ids(gate, {rel: old}, {rel: old}, tmp_path) == [], "an equal copy is the same rule"
    renamed = changed.replace("Rule-ID: RULE-", "Rule-ID: RULE-NEXT-")
    assert reused_ids(gate, {rel: old}, {rel: renamed}, tmp_path) == []


def test_the_debt_does_not_grow():
    assert len(json.loads(DEBT.read_text())["sections"]) <= DEBT_MAX


def test_NEGATIVE_the_PR_1036_change_is_refused(gate):
    """The same section without its two lines must be red, or a green above means nothing."""
    f = REPO / "CLAUDE.md"
    text = "\n".join(l for l in gate.read_text(str(f)).splitlines()
                     if not l.startswith(("Rule-ID:", "Enforced by:")))
    bad = judge(gate, f, text, json.loads(DEBT.read_text())["sections"])
    assert bad == [(h, "no 'Rule-ID:' line") for h in ("## Project Structure", "## Conventions", "## Commands")]


def test_NEGATIVE_an_enforcer_that_does_not_exist_is_refused(gate):
    text = "# T\n\nx\n\nRule-ID: RULE-X\nEnforced by: ~/projects/kipi-system/no/such/test_x.py\n"
    assert "does not exist" in judge(gate, REPO / "CLAUDE.md", text, {})[0][1]

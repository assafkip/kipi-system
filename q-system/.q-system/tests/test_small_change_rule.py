"""Hold the small-change rule to one number and one same-fault sentence.

Holds RULE-2026-12-25-SMALL, RULE-2026-12-25-SMALL-CORE and RULE-2026-12-25-SMALL-CONV (ASK-4617).
Named by RULE-2026-12-25-SMALL-GLOBAL, the same text in this Mac's global CLAUDE.md. That file is
outside the repo, so this test does not read it.
"""
import importlib.util
import re
import subprocess
import sys
from pathlib import Path
import pytest
REPO = Path(__file__).resolve().parents[3]
DRAFTER = REPO / "q-system/.q-system/scripts/linear-dor-drafter.py"
WORKER = REPO / "q-system/.q-system/scripts/linear-worker.sh"
PLACES = [
    ".claude/rules/small-changes.md",
    "CLAUDE.md",
    "AGENTS.md",
    "q-system/CLAUDE.md",
    "q-system/.q-system/sana-startup.json",
    "plugins/kipi-dsse/commands/issue-start.md",
    "plugins/prd-os/commands/prd-split.md",
    "plugins/prd-os/skills/prd-os/SKILL.md",
    "plugins/prd-os/templates/issue.md",
    "plugins/prd-os/templates/prd.md",
    "q-system/marketing/templates/prd.md",
    "plugins/prd-os/templates/review-rubric.md",
]
PROMPT_NAMES = ["drafter", "redrafter", "worker", "second runner", "rework"]
def _load(name, path):
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module
LIMIT = _load("change_size_small_rule", REPO / "q-system/.q-system/scripts/change-size.py").PR_MAX_LINES
def _ends_unescaped_quote(line):
    if not line.endswith('"'):
        return False
    before = line[:-1]
    return (len(before) - len(before.rstrip("\\"))) % 2 == 0
def _block(lines, marker):
    found = [i for i, line in enumerate(lines) if marker in line]
    assert len(found) == 1, f"{marker!r}: found {len(found)} starts"
    start = found[0]
    for end in range(start + 1, len(lines)):
        if _ends_unescaped_quote(lines[end]):
            return "\n".join(lines[start:end + 1])
    raise AssertionError(f"{marker!r}: no unescaped closing quote")
def prompts():
    drafter = _load("linear_dor_drafter_small_rule", DRAFTER)
    lines = WORKER.read_text().splitlines()
    # Both worker prompts take the same-fault line from this one text (ASK-3829). A prompt that
    # stops taking it keeps the bare name here, and test_prompt_carries_rule goes red.
    whole = _block(lines, ' WHOLE_FIRST="')
    return {
        "drafter": drafter.PROMPT.format(
            files_rule=drafter.FILES_RULE, size_rule=drafter.SIZE_RULE,
            project="p", title="t", description="d", route=""),
        "redrafter": drafter.REDRAFT_PROMPT.format(
            attempt=1, cap=2, files_rule=drafter.FILES_RULE,
            size_rule=drafter.SIZE_RULE, project="p", title="t",
            old_dor="o", reason="r", route=drafter.MAY_NARROW),
        "worker": _block(lines, 'PROMPT="You are Sana, the kipi Systems Engineer').replace("$WHOLE_FIRST", whole),
        "second runner": _block(lines, 'CODEX_PROMPT="You are the SECOND runner').replace("$WHOLE_FIRST", whole),
        "rework": _block(lines, "## THIS IS A REWORK, NOT A FRESH START"),
    }
def problems(text, limit, size=True):
    text = " ".join(text.split())
    numbers = re.findall(r"under (\d+) changed lines", text)
    found = []
    if size and not numbers:
        found.append("missing 'under N changed lines'")
    found.extend(f"wrong number {n}, expected {limit}" for n in numbers if int(n) != limit)
    if not re.search("same fault", text, re.I):
        found.append("missing 'same fault'")
    return found
@pytest.mark.parametrize("place", PLACES)
def test_place_carries_rule(place):
    path = REPO / place
    assert path.is_file(), f"{place}: missing; {problems('', LIMIT)}"
    found = problems(path.read_text(), LIMIT)
    assert not found, f"{place}: {found}"
@pytest.mark.parametrize("name", PROMPT_NAMES)
def test_prompt_carries_rule(name):
    found = problems(prompts()[name], LIMIT, size=name != "rework")
    assert not found, f"{name}: {found}"
def test_drafter_sends_size_rule_in_both_templates():
    source = DRAFTER.read_text()
    assert source.count("size_rule=SIZE_RULE") >= 2, "a format call does not pass size_rule"
    assert source.count("does not cover, never a part of it") == 2, "a Not doing bullet invites a part"
def test_no_tracked_text_names_another_number():
    # One word with -r (git's default) so change-size.py sees a tree scan and runs it on every PR.
    command = "git grep -hoPr".split() + [
        r"under \d+ changed lines", "--",
        ".claude", "plugins", "q-system/.q-system/scripts",
        "q-system/canonical/decisions.md", "*.md",
        ":!.prd-os", ":!q-system/output", ":!q-system/lessons", ":!**/fixtures/**",
    ]
    result = subprocess.run(command, cwd=REPO, capture_output=True, text=True)
    assert result.returncode in (0, 1), result.stderr
    found = {int(n) for n in re.findall(r"under (\d+) changed lines", result.stdout)}
    assert found == {LIMIT}, f"{found} != {{{LIMIT}}}: {result.stdout}"
def test_check_can_fail():
    size_sentence = f"Keep the whole change under {LIMIT} changed lines, tests counted."
    fault_sentence = "If it is a fault, cover the same fault everywhere."
    good = f"{size_sentence} {fault_sentence}"
    assert problems(good, LIMIT) == []
    for bad in (fault_sentence, size_sentence, good.replace(str(LIMIT), "9"), f"{good} under 9 changed lines"):
        assert problems(bad, LIMIT), bad
    assert problems(good.replace(" ", "\n"), LIMIT) == []
GATE = _load("exec_ticket_gate_small_rule", REPO / "q-system/.q-system/scripts/exec_ticket_gate.py")
SPLIT = _load("prd_split_small_rule", REPO / "plugins/prd-os/scripts/prd_split.py")
CUT_PLACES = [p for p in PLACES if not p.endswith(("/issue.md", "/review-rubric.md"))]
# PR #1762 told the drafter to name the parts under "Not doing" after #1766 had made them lines,
# so the ticket would have gone Done after part 1. CLASHES: a sentence of a finished prompt that
# forbids the parts, and the words that must stand beside it.
CLASHES = [("exactly these five bullets", "the one bullet allowed beyond the five"),
           ("arrowing the outcome is correct", "Without parts,"),
           ("cannot be done in that, refuse it", "(with parts: only this run's part)")]
def cut_ticket(flat):
    found = re.search(r"`(- \[ \] Part 1: [^`]*)`", flat)
    ticket = ["## Definition of Ready", "- **Files:** `src/one.py`, `src/two.py`",
              "- **Not doing:** the adjacent thing"]
    if not found:
        return "\n".join(ticket) + " `src/two.py`"
    parts = ["- **Parts:**"] if "**Parts:**" in flat else []
    parts += [found[1], found[1].replace("Part 1:", "Part 2:") + " src/two.py"]
    return "\n".join(ticket + parts)
def cut_problems(text):
    flat = " ".join(text.split()).replace("\\`", "`").replace('\\"', '"')
    ticket = cut_ticket(flat)
    parts = GATE.ticket_parts(ticket)
    fields = SPLIT._dor_fields(SPLIT._dor_section(ticket))
    checks = {f"ticket_parts: {parts}": (len(parts), [done for done, _ in parts]) == (2, [False, False]),
              "part_note: not part 1 of 2": "part 1 of 2" in GATE.part_note(ticket),
              "src/two.py under Not doing": "src/two.py" not in fields["not doing"],
              "no never under Not doing": re.search(r"never under (\"Not doing\"|'Not doing')", flat) is not None,
              "under Not doing without never": not re.search(r'(?<!never )under ["\']?Not doing', flat),
              "a way past the limit": not re.search("Size-exception|opened before the rule|already open is", flat),
              **{f"{said} WITHOUT {beside}": said not in flat or beside in flat for said, beside in CLASHES}}
    return [message for message, ok in checks.items() if not ok]
@pytest.mark.parametrize("name", CUT_PLACES + ["q-system/canonical/decisions.md", "drafter", "redrafter", "worker"])
def test_cut_ticket_is_read(name):
    text = (REPO / name).read_text() if "." in name else prompts()[name]
    assert cut_problems(text) == [], name
def test_cut_check_can_fail():
    good = (REPO / CUT_PLACES[0]).read_text()
    for name, clash in zip(("drafter", "redrafter", "redrafter", "worker"), CLASHES[:1] + CLASHES):
        assert f"{clash[0]} WITHOUT" in str(cut_problems(prompts()[name].replace(clash[1], ""))), name
    for text, why in (
            ("name the other parts under Not doing.", "ticket_parts: []"),
            ("name the parts, each working alone, and build only the first.", "ticket_parts: []"),
            (good + " A PR opened before the rule goes on.", "a way past the limit"),
            (good.replace("**Parts:**", "parts"), "src/two.py under Not doing"),
            (good.replace("never under", "under"), "under Not doing without never")):
        assert why in cut_problems(text), text[:60]

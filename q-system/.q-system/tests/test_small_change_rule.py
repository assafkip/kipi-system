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
    "plugins/kipi-dsse/commands/issue-start.md",
    "plugins/prd-os/commands/prd-split.md",
    "plugins/prd-os/skills/prd-os/SKILL.md",
    "plugins/prd-os/templates/issue.md",
    "plugins/prd-os/templates/prd.md",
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
    return {
        "drafter": drafter.PROMPT.format(
            files_rule=drafter.FILES_RULE, size_rule=drafter.SIZE_RULE,
            project="p", title="t", description="d"),
        "redrafter": drafter.REDRAFT_PROMPT.format(
            attempt=1, cap=2, files_rule=drafter.FILES_RULE,
            size_rule=drafter.SIZE_RULE, project="p", title="t",
            old_dor="o", reason="r"),
        "worker": _block(lines, 'PROMPT="You are Sana, the kipi Systems Engineer'),
        "second runner": _block(lines, 'CODEX_PROMPT="You are the SECOND runner'),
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
    count = source.count("size_rule=SIZE_RULE")
    assert count >= 2, f"linear-dor-drafter.py: {count} format calls pass size_rule"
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
    assert problems(good.replace(size_sentence, ""), LIMIT)
    assert problems(good.replace(str(LIMIT), str(LIMIT + 100)), LIMIT)
    assert problems(good.replace(fault_sentence, ""), LIMIT)
    assert problems(f"{good} under {LIMIT + 100} changed lines", LIMIT)
    wrapped = (f"Keep the whole change under {LIMIT} changed\nlines, tests counted. "
               "If it is a fault, cover the same\nfault everywhere.")
    assert problems(wrapped, LIMIT) == []
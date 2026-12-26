"""Which rules load on demand, and the one frontmatter key that makes that true (ASK-5377).

Scar, measured 2026-11-17: `design-auto-invoke.md` declared its scope under `globs:`.
Claude Code honors `paths:` only, so the rule loaded at the start of every session and
every subagent while `instruction-budget-audit.py` counted it as conditional. A scope
written under the wrong key is an always-on rule that reads as a scoped one.

Why scope at all: a full subagent started at 91,995 tokens and about 27k of that was
always-loaded rule files, written cold on 789 subagent launches in one week.

This file is the enforcer the rule_gate reads for:
  RULE-2026-11-17-SCOPE-DESIGN    design-auto-invoke.md
  RULE-2026-11-17-SCOPE-DOGFOOD   dogfood-gate.md
  RULE-2026-11-17-SCOPE-SKILLHOOK skill-hook-pairing.md
  RULE-2026-11-17-SCOPE-MODEL     model-allocation.md
  RULE-2026-11-17-SCOPE-WIRING    wiring-check.md

What it does NOT prove: that Claude Code loads a rule when a matching file is touched.
That is the harness's behaviour; the receipt for it is a fresh-session `/context`.
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
RULES = REPO / ".claude" / "rules"

# Patterns that match every file: a rule carrying one is always-on whatever it claims.
CATCH_ALL = {"*", "**", "**/*", "**/**"}  # same set as the budget audit's CATCH_ALL_PATTERNS

# Page sources, shared by the two design rules. Repo-wide on purpose: these rules ship to
# instances by `kipi update`, and an instance's public pages are not under sites/. The old
# `sites/**` scope would have kept the rule off every instance page even once honored.
PAGE_GLOBS = {"**/*.html", "**/*.css", "**/*.tsx", "**/*.jsx"}

# rule file -> (Rule-ID, patterns the scope must keep). Each required pattern is the
# surface where the rule's own subject lives, so narrowing past it switches the rule off
# for the work it governs.
SCOPED = {
    "design-auto-invoke.md": ("RULE-2026-11-17-SCOPE-DESIGN", PAGE_GLOBS),
    "dogfood-gate.md": ("RULE-2026-11-17-SCOPE-DOGFOOD", PAGE_GLOBS | {"plugins/kipi-design/**"}),
    # The pairing's subject is a skill and the hook script wired for it in settings.
    "skill-hook-pairing.md": (
        "RULE-2026-11-17-SCOPE-SKILLHOOK",
        {"plugins/**", "**/SKILL.md", "**/hooks.json", ".claude/settings*.json",
         ".claude/skills/**", "q-system/.q-system/scripts/**"},
    ),
    # Agent frontmatter plus the tier tables, which the rule says change together.
    "model-allocation.md": (
        "RULE-2026-11-17-SCOPE-MODEL",
        # validate-separation.py is the validator script holding those tables (Gate 1.1b).
        {".claude/agents/**", "**/agents/*.md", "validate-separation.py"},
    ),
    # Done-means-wired governs any code, hook, agent, bus or canonical change.
    "wiring-check.md": (
        "RULE-2026-11-17-SCOPE-WIRING",
        {"plugins/**", ".claude/**", "**/*.py", "**/*.sh", "**/*.js", "**/*.ts",
         "**/*.plist", "**/hooks.json", ".mcp.json", "**/canonical/**", "agent-pipeline/**",
         "**/*.json", "**/*.yml", "**/*.yaml"},
    ),
    # ASK-6057: narrowed off q-system/output/ by the rescope op. Their witnesses
    # live in rule-scope-witnesses.json and are checked below.
    "folder-structure.md": (
        "RULE-2026-11-30-SCOPE-FOLDER",
        {"CLAUDE.md", ".claude/**/*", "plugins/**/*", "q-system/*.md", "q-system/.q-system/**",
         "q-system/output/prd-*"},
    ),
    "voice-loop-anywhere.md": ("RULE-2026-11-30-SCOPE-VOICELOOP", {"**/marketing/**/*.md"}),
    "morning-pipeline.md": (
        "RULE-2026-11-30-SCOPE-MORNING",
        {"q-system/.q-system/**", "q-system/output/morning-log-*.json"},
    ),
    "sycophancy.md": (
        "RULE-2026-11-30-SCOPE-SYCO",
        {"q-system/.q-system/agent-pipeline/**", "q-system/canonical/decisions.md"},
    ),
    # ASK-6173 step 7: scoped, not always-on, because the always-on budget was already over
    # its baseline and the founder-voice skill description carries the definition every
    # session. The subject: the voice gates, the opt-in file, the skill, any scope registry.
    "voice-scope.md": (
        "RULE-2026-12-01-VSCOPE",
        {"q-system/.q-system/scripts/voice-*.py", "q-system/.q-system/data/voice-*",
         "plugins/kipi-core/skills/founder-voice/**", "**/voice-scope*", "**/voice_scope*"},
    ),
    # ASK-7953: scoped, not always-on, for the same budget reason. The subject: writing a
    # patch (code or its config) and writing the root cause analysis that replaces patch 3.
    "three-patches-then-rca.md": (
        "RULE-2026-12-23-SCOPE-PATCHES",
        {"**/*.py", "**/*.sh", "**/*.json", "q-system/output/rca/**"},
    ),
    # ASK-4617: scoped for the same budget reason. The subject: changing code, and the order
    # it is built under. The always-loaded pointer is one line in q-system/CLAUDE.md.
    "small-changes.md": (
        "RULE-2026-12-25-SCOPE-SMALL",
        {"**/*.py", "**/*.sh", "**/*.js", "**/*.ts", "**/*.json", "**/*.yml", "plugins/**", ".prd-os/**"},
    ),
    # ASK-8001: was `**/*`, so always-on in fact. Its first layer is token-guard.py, which
    # runs on every tool call and prints its own message whether or not the rule is loaded.
    # What the text adds (echo the plan, two grep passes) is about changing code, so it
    # loads on that surface, extensionless scripts and pipeline prompts included.
    # Its first scope (#1696) was RULE-2026-12-24-SCOPE-TOKDISC. That id stays named here:
    # a copy that has not synced yet still carries it, and the gate looks for it in this file.
    "token-discipline.md": (
        "RULE-2026-12-24-SCOPE-TOKCODE",
        {"plugins/**", ".claude/**", "**/*.py", "**/*.sh", "**/*.js", "**/*.ts",
         "**/*.plist", "**/hooks.json", ".mcp.json", "**/canonical/**", "**/agent-pipeline/**",
         "kipi", ".githooks/**",
         "**/*.json", "**/*.yml", "**/*.yaml"},
    ),
}

_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---(?:\n|\Z)", re.S)


def frontmatter_lists(text):
    """Return {key: [items]} for the top-level list keys of a rule's frontmatter."""
    match = _FRONTMATTER.match(text)
    if not match:
        return {}
    lists, key = {}, None
    for line in match.group(1).splitlines():
        top = re.match(r"^([A-Za-z_-]+):\s*$", line)
        item = re.match(r"""^\s+-\s+["']?([^"']+)["']?\s*$""", line)
        if top:
            key = top.group(1)
            lists[key] = []
        elif item and key:
            lists[key].append(item.group(1).strip())
        else:
            key = None
    return lists


def scope_violations(text, required):
    """Every reason this rule text does not hold the scope `required` asks for."""
    lists = frontmatter_lists(text)
    found = []
    if "globs" in lists:
        found.append("uses `globs:`, which Claude Code ignores; the rule loads every session")
    paths = set(lists.get("paths", []))
    if not paths:
        found.append("has no `paths:` list, so it is always-on")
    if paths & CATCH_ALL:
        found.append("carries a catch-all pattern, so it is always-on")
    missing = required - paths
    if missing:
        found.append("scope dropped " + ", ".join(sorted(missing)))
    return found


def test_no_rule_declares_its_scope_under_globs():
    wrong = [p.name for p in sorted(RULES.glob("*.md")) if "globs" in frontmatter_lists(p.read_text())]
    assert not wrong, f"`globs:` is not honored, use `paths:`: {wrong}"


def test_scoped_rules_hold_their_scope():
    for name, entry in SCOPED.items():
        problems = scope_violations((RULES / name).read_text(), entry[1])
        assert not problems, f"{name}: {problems}"


def test_scoped_rules_name_this_enforcer():
    for name, entry in SCOPED.items():
        rule_id = entry[0]
        text = (RULES / name).read_text()
        assert f"Rule-ID: {rule_id}" in text, f"{name} lost its Rule-ID line"
        assert "test_rule_path_scope.py" in text, f"{name} no longer names its enforcer"


def _budget_audit():
    import importlib.util
    path = REPO / "q-system" / ".q-system" / "scripts" / "instruction-budget-audit.py"
    spec = importlib.util.spec_from_file_location("instruction_budget_audit", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_budget_audit_ignores_globs(tmp_path):
    """The audit counted a globs:-scoped rule as conditional while Claude Code loaded it
    every session. A planted globs-only rule must count as always-on, a paths: one not."""
    audit = _budget_audit()
    body = "\n# R\n\nline\n"
    globs_rule = tmp_path / "g.md"
    globs_rule.write_text('---\ndescription: d\nglobs:\n  - "**/*.html"\n---' + body)
    paths_rule = tmp_path / "p.md"
    paths_rule.write_text('---\ndescription: d\npaths:\n  - "**/*.html"\n---' + body)
    star_rule = tmp_path / "s.md"
    star_rule.write_text('---\ndescription: d\npaths:\n  - "*"\n---' + body)
    assert audit.is_effectively_always_on(str(globs_rule))
    assert not audit.is_effectively_always_on(str(paths_rule))
    assert audit.is_effectively_always_on(str(star_rule))
    assert audit.CATCH_ALL_PATTERNS == CATCH_ALL


def test_the_check_goes_red_on_each_planted_defect():
    required = {"**/*.html"}
    good = '---\ndescription: d\npaths:\n  - "**/*.html"\n---\n\n# R\n'
    assert scope_violations(good, required) == []
    planted = {
        "globs key": good.replace("paths:", "globs:"),
        "no frontmatter": "# R\n\nbody\n",
        "catch-all": good.replace('"**/*.html"', '"**/*.html"\n  - "**/*"'),
        "narrowed": good.replace("**/*.html", "sites/never/*.html"),
    }
    for label, text in planted.items():
        assert scope_violations(text, required), f"planted defect not caught: {label}"


# ---------------------------------------------------------------- ASK-6057
# The rescope witnesses, re-checked against the LIVE rules on every run, so a later
# edit that drops a governed path or re-widens onto a spared one goes red here, not
# only at apply time. Matching uses the engine's own scope_matches: one reader.
import json  # noqa: E402
import subprocess  # noqa: E402
import importlib.util as _ilu  # noqa: E402

SCRIPTS = REPO / "q-system" / ".q-system" / "scripts"
WITNESSES = REPO / "q-system" / ".q-system" / "rule-scope-witnesses.json"
# One read under q-system/output/ (a plan): the rules it may still pull. Before
# ASK-6057 it was 9 rules, 31,378 file chars, 29,907 chars sent. A rule added to
# this set is a deliberate change made here, never a silent widening.
OUTPUT_READ = "q-system/output/plans/new-plan-2026-11-30.md"
OUTPUT_READ_RULES = {"anti-misclassification.md", "content-output.md", "linear-first.md",
                     "security.md"}


def _load(name, path):
    spec = _ilu.spec_from_file_location(name, path)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ENGINE = _load("apply_claude_changes", SCRIPTS / "apply_claude_changes.py")


def _paths(name):
    return frontmatter_lists((RULES / name).read_text()).get("paths", [])


# PR #979 review minor 1: SCOPED restates the rule's own globs, so a scope that matched no
# voice file stayed green. These are real tracked files the rule describes; each must exist
# AND load the rule, judged by the engine's matcher.
VSCOPE_GOVERNS = ("q-system/.q-system/scripts/voice-stop-gate.py",
                  "q-system/.q-system/scripts/voice-dna-loader.py",
                  "plugins/kipi-core/skills/founder-voice/SKILL.md")


def _vscope_misses(scope):
    return [p for p in VSCOPE_GOVERNS if not (REPO / p).is_file() or not ENGINE.scope_matches(scope, p)]


def test_the_voice_scope_rule_loads_on_the_files_it_describes():
    assert _vscope_misses(_paths("voice-scope.md")) == []


def test_the_voice_scope_witness_can_fail():
    # Judged on the matcher alone, with the files present, so the control cannot pass
    # because a file went missing (PR #979 round 2 nit).
    assert all((REPO / p).is_file() for p in VSCOPE_GOVERNS)
    narrow = ["q-system/.q-system/data/voice-*", "**/voice_scope*"]
    assert not any(ENGINE.scope_matches(narrow, p) for p in VSCOPE_GOVERNS)
    assert _vscope_misses(narrow) == list(VSCOPE_GOVERNS)


def test_witnesses_hold_against_the_live_rules():
    data = json.loads(WITNESSES.read_text())
    assert data["rules"], "no witnesses"
    for name, entry in data["rules"].items():
        scope = _paths(name)
        for path in entry["governs"]:
            assert ENGINE.scope_matches(scope, path), f"{name} no longer loads on governed {path}"
        for path in entry.get("spares", []):
            assert not ENGINE.scope_matches(scope, path), f"{name} loads again on spared {path}"


def test_an_output_read_pulls_only_the_rules_that_govern_output():
    pulled = {p.name for p in sorted(RULES.glob("*.md"))
              if (s := _paths(p.name)) and ENGINE.scope_matches(s, OUTPUT_READ)}
    assert pulled == OUTPUT_READ_RULES, f"an output/ read pulls {sorted(pulled)}"


def test_folder_structure_still_covers_every_q_system_subtree_but_output():
    # folder-structure.md lists q-system subtrees by name since ASK-6057, so a new
    # one falls outside the layout rule. Red here, with the route to green named.
    tracked = subprocess.run(["git", "-C", str(REPO), "ls-files", "q-system"],
                             capture_output=True, text=True, check=True).stdout.split()
    tops = {p.split("/")[1] for p in tracked if p.count("/") >= 2} - {"output"}
    scope = _paths("folder-structure.md")
    missing = sorted(t for t in tops if not ENGINE.scope_matches(scope, f"q-system/{t}/x.md"))
    assert not missing, (
        f"folder-structure.md does not cover q-system/{missing}. Widening a rule scope is out "
        f"of reach of apply-claude-changes.sh by design (PR #960): add the glob in a reviewed "
        f"PR to .claude/rules/folder-structure.md, or move the files under a listed subtree.")


def test_voice_loop_scope_covers_every_draft_voice_lint_sees():
    # The rule is about drafts; voice-lint.py is_published_path is the one definition
    # of a draft. Superset over every tracked .md plus one sample per pattern shape.
    vl = _load("voice_lint", SCRIPTS / "voice-lint.py")
    scope = _paths("voice-loop-anywhere.md")
    tracked = subprocess.run(["git", "-C", str(REPO), "ls-files", "*.md"],
                             capture_output=True, text=True, check=True).stdout.split()
    data = json.loads(WITNESSES.read_text())["rules"]["voice-loop-anywhere.md"]
    samples = data["governs"] + [
        "q-system/output/a/b-post-c/d.md", "q-system/output/linkedin-x/y.md",
        "q-system/output/medium-x/y.md", "q-system/output/substack-x/y.md",
        "a/marketing/b/c.md", "a/articles/b/c.md"]
    for path in data["governs"]:
        assert vl.is_published_path(path), f"witness {path} is not a draft to voice-lint"
    missed = [p for p in tracked + samples if p.endswith(".md") and vl.is_published_path(p)
              and not ENGINE.scope_matches(scope, p)]
    # Red only when voice-lint's draft list grows. rescope refuses widening, so the
    # matching scope change is a reviewed PR to the rule, outside apply-claude-changes.
    assert not missed, (f"voice-loop-anywhere.md misses drafts: {missed[:5]}. Widening a rule "
                        f"scope is out of reach of apply-claude-changes.sh by design (PR #960).")

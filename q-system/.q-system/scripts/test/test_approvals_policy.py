#!/usr/bin/env python3
"""ASK-7788: .claude/approvals.yml stays an observe-mode policy.

The policy keeps an approval only over a push that keeps the same intent, and the
.claude rule never reuses seats. This pins the shape; it does not judge the
Claude Approvals app or the fleet's own approval-carry gate.
"""
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[4]
POLICY = ROOT / ".claude" / "approvals.yml"
TEST_PATH = Path(__file__).resolve().relative_to(ROOT).as_posix()
FRAGMENT_PATH = (
    "q-system/.q-system/capability/expected_tests/"
    "q-system__.q-system__scripts__test__test_approvals_policy.py.json"
)
FRAGMENT = ROOT / FRAGMENT_PATH
ALL = "**"
CLAUDE = "**/.claude/**"


def load():
    assert POLICY.is_file(), f"missing {POLICY.relative_to(ROOT)}"
    data = yaml.safe_load(POLICY.read_text())
    assert isinstance(data, dict), "policy is not a mapping"
    return data


def rule_for(data, path):
    matches = [r for r in data.get("rules") or [] if path in (r.get("paths") or [])]
    assert len(matches) == 1, f"expected one rule on {path}, found {len(matches)}"
    return matches[0]


def seat_counts(rule):
    verdicts = [rule.get("verdict") or {}]
    verdicts += [o.get("verdict") or {} for o in rule.get("override") or []]
    counts = []
    for verdict in verdicts:
        seats = verdict.get("seats")
        if isinstance(seats, int):
            counts.append(seats)
        elif isinstance(seats, list):
            counts.extend(s.get("count", 0) for s in seats if isinstance(s, dict))
    return counts


def test_policy_file_is_version_1_observe_mode():
    data = load()
    assert data.get("version") == 1
    assert data.get("mode") == "observe"


def test_no_rule_asks_for_more_than_one_seat():
    data = load()
    too_many = {}
    for i, rule in enumerate(data.get("rules") or []):
        counts = seat_counts(rule)
        if any(n > 1 for n in counts):
            too_many[rule.get("purpose", i)] = counts
    assert too_many == {}, f"rules asking for more than one seat: {too_many}"


def test_all_rule_reuses_seats_only_for_the_same_intent():
    rule = rule_for(load(), ALL)
    assert (rule.get("reuse") or {}).get("seats") == "claude/diff <= same_intent"


def test_claude_rule_inherits_and_never_reuses_seats():
    rule = rule_for(load(), CLAUDE)
    assert rule.get("nested") == "inherit"
    reuse = rule.get("reuse")
    assert reuse is None or (isinstance(reuse, dict) and "seats" not in reuse), \
        "the .claude rule must not keep an approval over a push"


def test_capability_gate_declares_this_test_with_pytest():
    assert FRAGMENT.is_file(), f"missing capability declaration {FRAGMENT_PATH}"
    assert json.loads(FRAGMENT.read_text()) == {
        "path": TEST_PATH,
        "runner": "pytest",
    }


def test_capability_gate_skips_this_test_on_instances():
    sys.path.insert(0, str(ROOT / "q-system" / ".q-system" / "scripts"))
    import capability_manifest

    errors = []
    manifest = capability_manifest.load(ROOT, errors)
    assert errors == []
    assert TEST_PATH in (manifest or {}).get("skeleton_only", [])



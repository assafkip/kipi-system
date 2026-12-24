#!/usr/bin/env python3
"""Every hold label maps to an installed consumer (ASK-4011).

Founder, 2026-11-08: "We cannot have these things get stuck again on rules that
are not being enforced and then tickets don't get done because they're waiting for
someone that doesn't exist."

THE CENSUS IS TAKEN BY CODE. The labels come from linear-worker.sh ready() itself,
parsed with ast, never from a list typed here: a list typed here agrees on the day
it is written and then a new refusal lands beside it and passes. Each label must
have a row in hold-label-consumers.json, and each row must name:
  * an in-repo script whose source carries the label literal (it can select on it),
    run by a committed com.kipi template that is not retired and whose
    ProgramArguments reach the script, directly or through one `./kipi <verb>` hop;
  * or code in another repo, named with repo, file, marker, job and owner;
  * or a `missing` entry with the ticket that builds the consumer. That set may only
    shrink: MISSING_CEILING below, and origin/main's copy when git can read it.

A CONSUMER THAT STOPS IS NOT AN EXIT. Every `*_CAP` constant in a consumer's source
is classified in its row as per-ticket (it can strand the ticket, so it names what
takes it out next) or not (a batch bound). PR #666 round 1 major 2: needs-scope read
as covered while linear-dor-drafter.py:1182 keeps the label ON at REDRAFT_CAP.

RED FIRST. On main hold-label-consumers.json does not exist, so no label maps.
The negative self-tests run the same checker on fixture sources that add a refusal
(top level, nested one block deep, and behind `not helper(i)`), drop a consumer's
literal, name an uninstalled job, grow `missing`, and cap a consumer without saying
what happens at the cap.
"""
from __future__ import annotations

import ast
import functools
import hashlib
import importlib.util
import json
import pathlib
import re
import subprocess
import textwrap
from datetime import timedelta

import pytest

HERE = pathlib.Path(__file__).resolve().parent
QDIR = HERE.parent
REPO = QDIR.parents[1]
REGISTRY = QDIR / "hold-label-consumers.json"
WORKER = QDIR / "scripts" / "linear-worker.sh"
REGISTRY_REL = "q-system/.q-system/hold-label-consumers.json"

# The labels with no consumer at the time each was written down. Remove one when its
# consumer ships. Adding one here is a decision a reviewer sees, never a drift.
MISSING_CEILING = frozenset({"owner:assaf", "triage:held"})

# The labels allowed an `outside_consumer` row. This test cannot verify another repo's
# code, so five non-empty strings would otherwise turn a `missing` row green and read
# as the missing set shrinking (PR #666 review, minor). Adding a label here is an edit
# to this file, so the reviewer reads the claim next to the row that makes it.
# Empty from #663 (ASK-4031) until ASK-7455: needs-live-check is cleared by chief's
# scripts/live_close_gate.py (com.chief.livegate), which chief's own suite holds
# (tests/test_live_close_gate.py). This repo cannot read that code.
OUTSIDE_ALLOWED = frozenset({"needs-live-check"})

# The labels whose consumer gives up after a per-ticket cap and leaves the hold on, so
# the row names a TICKET rather than the next consumer. Same ratchet as MISSING_CEILING
# and for the same reason, one rung weaker than `missing`: a consumer exists and works
# for the first N attempts. Not intersected with origin/main's copy the way `missing`
# is -- origin has no `caps` at all, so an intersection would empty the ceiling and the
# census would go red on its own population.
CAP_GAP_CEILING = frozenset({"needs-scope"})

# A per-ticket bound in a consumer's source, at module level. The name is what the row
# classifies, so a cap that is renamed or removed fails the registry rather than
# silently losing its classification.
CAP_RE = re.compile(r"^([A-Z][A-Z0-9_]*CAP)\s*=\s*\d+", re.M)


# --- the census ---------------------------------------------------------------

def ready_source(worker_text: str) -> str:
    """The python heredoc in linear-worker.sh that defines ready()."""
    blocks = re.findall(r"<<'PY'\n(.*?)\nPY\n", worker_text, flags=re.S)
    hits = [b for b in blocks if "\ndef ready(" in b]
    assert len(hits) == 1, f"expected one heredoc defining ready(), found {len(hits)}"
    return hits[0]


def _str_constants(tree: ast.Module) -> dict:
    out = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            out[node.targets[0].id] = node.value.value
    return out


def _labels_under(node, consts: dict, funcs: dict, sign: int, seen: frozenset):
    """(label, polarity) for every label test reachable from `node`.

    `sign` carries the polarity of the surrounding refusal. It starts at +1 (the
    refusal fires when the condition is true) and FLIPS under `not`, because
    `if not has_owner(i): return False` holds the ticket when the label is ABSENT.
    A call to a module function is followed with the sign it was reached under, so
    a refusal written as `not helper(i)` is counted (PR #666 round 1, major 1).
    """
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        yield from _labels_under(node.operand, consts, funcs, -sign, seen)
        return
    if (isinstance(node, ast.Compare) and len(node.ops) == 1
            and isinstance(node.comparators[0], ast.Name) and node.comparators[0].id == "labels"):
        left = node.left
        value = (left.value if isinstance(left, ast.Constant) and isinstance(left.value, str)
                 else consts.get(left.id) if isinstance(left, ast.Name) else None)
        if value is not None:
            holds_when_present = isinstance(node.ops[0], ast.In)
            if sign < 0:
                holds_when_present = not holds_when_present
            yield value, "present" if holds_when_present else "absent"
        return
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in funcs and node.func.id not in seen):
        for stmt in funcs[node.func.id].body:
            yield from _labels_under(stmt, consts, funcs, sign, seen | {node.func.id})
        return
    for child in ast.iter_child_nodes(node):
        yield from _labels_under(child, consts, funcs, sign, seen)


def _is_refusal(node) -> bool:
    return (isinstance(node, ast.If) and bool(node.body)
            and isinstance(node.body[0], ast.Return)
            and isinstance(node.body[0].value, ast.Constant)
            and node.body[0].value.value is False)


def refused_labels(src: str) -> dict:
    """label -> polarity, for every `if <cond>: return False` in ready(), AT ANY DEPTH.

    PR #666 round 1, major 1: this read only the top level of ready()'s body, so a
    refusal nested one block deeper landed with no registry row and CI stayed green.
    ast.walk reaches every nested If; _labels_under follows helper calls and `not`.
    """
    tree = ast.parse(src)
    consts = _str_constants(tree)
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    out = {}
    for node in ast.walk(funcs["ready"]):
        if not _is_refusal(node):
            continue
        for label, polarity in _labels_under(node.test, consts, funcs, 1, frozenset()):
            out[label] = polarity
    return out


# --- the jobs the fleet installs -----------------------------------------------

def committed_templates(repo: pathlib.Path) -> dict:
    """label -> template text, from the same set install-plist.sh enumerates."""
    try:
        rels = subprocess.run(["git", "-C", str(repo), "ls-files", "--",
                               "*/com.kipi.*.plist", "com.kipi.*.plist"],
                              capture_output=True, text=True, check=True).stdout.split()
        paths = [repo / r for r in rels]
    except (OSError, subprocess.CalledProcessError):
        paths = list((repo / "q-system/.q-system/scripts").glob("com.kipi.*.plist"))
    return {p.stem: p.read_text() for p in paths if p.is_file()}


def kipi_case(kipi_text: str, verb: str) -> str:
    m = re.search(rf"^\s*{re.escape(verb)}\)\s*$(.*?)^\s*;;", kipi_text, flags=re.M | re.S)
    return m.group(1) if m else ""


# --- the checker ----------------------------------------------------------------

def cap_problems(label: str, consumer: dict, src: str) -> tuple:
    """(problems, strands_the_ticket) for one consumer's caps.

    Every `*_CAP` constant the source defines is classified in the row, both
    directions, so a new cap landing in a consumer fails CI until somebody says
    whether reaching it strands the ticket.
    """
    out = []
    in_src = set(CAP_RE.findall(src))
    declared = consumer.get("caps") or {}
    for name in sorted(in_src - set(declared)):
        out.append(f"{label}: {consumer.get('path')} caps {name} and the row does not say "
                   f"whether reaching it strands the ticket")
    for name in sorted(set(declared) - in_src):
        out.append(f"{label}: row classifies cap {name}, which {consumer.get('path')} "
                   f"no longer defines")
    strands = False
    for name in sorted(set(declared) & in_src):
        c = declared[name] or {}
        if c.get("per_ticket"):
            ticket = ((c.get("after_cap") or {}).get("ticket") or "")
            if not re.fullmatch(r"ASK-\d+", ticket):
                out.append(f"{label}: {name} strands the ticket and its after_cap names "
                           f"no ticket that builds the next consumer")
            else:
                strands = True
        elif not c.get("what"):
            out.append(f"{label}: {name} is declared not per-ticket with no reason")
    return out, strands


def problems(registry: dict, refused: dict, templates: dict, read, missing_ceiling,
             outside_allowed=OUTSIDE_ALLOWED, cap_gap_ceiling=CAP_GAP_CEILING) -> list:
    """Every reason the registry fails its contract. [] means it holds.

    `read(rel)` returns a repo file's text or None; injected so the self-tests can
    run the same checker over fixtures.
    """
    out = []
    rows = registry.get("labels") or {}
    lanes = registry.get("lane_holds") or {}
    want = set(refused) | set(lanes)
    for label in sorted(want - set(rows)):
        out.append(f"{label}: refused but has no row (nothing named takes it out)")
    for label in sorted(set(rows) - want):
        out.append(f"{label}: row for a label nothing refuses (stale)")
    for label, polarity in sorted(refused.items()):
        row = rows.get(label) or {}
        if row and row.get("refused_when") != polarity:
            out.append(f"{label}: ready() refuses it when {polarity}, row says {row.get('refused_when')}")
    for label, lane in sorted(lanes.items()):
        text = read(lane.get("path", "")) or ""
        if lane.get("marker", "\0") not in text or f'"{label}"' not in text:
            out.append(f"{label}: lane hold not found in {lane.get('path')}")

    missing, cap_gaps = set(), set()
    for label, row in sorted(rows.items()):
        kinds = [k for k in ("consumer", "outside_consumer", "missing") if k in row]
        if len(kinds) != 1:
            out.append(f"{label}: needs exactly one of consumer, outside_consumer, missing; has {kinds}")
            continue
        kind = kinds[0]
        if kind == "missing":
            missing.add(label)
            if not re.fullmatch(r"ASK-\d+", (row["missing"].get("ticket") or "")):
                out.append(f"{label}: missing row names no ticket")
            continue
        if kind == "outside_consumer":
            oc = row["outside_consumer"]
            empty = [f for f in ("repo", "path", "marker", "job", "owner") if not oc.get(f)]
            if empty:
                out.append(f"{label}: outside consumer lacks {empty}")
            if label not in outside_allowed:
                out.append(f"{label}: an outside consumer this test cannot verify; add it to "
                           f"OUTSIDE_ALLOWED in the same PR so the claim is reviewed")
            continue
        c = row["consumer"]
        if c.get("path") and c.get("path") == row.get("refused_by"):
            # PR #666 round 2: naming the script that refuses the label as its consumer
            # turned a missing row green with nothing built. The refuser is never the exit.
            out.append(f"{label}: consumer {c['path']} is the script that refuses it")
            continue
        src = read(c.get("path", ""))
        if src is None:
            out.append(f"{label}: consumer {c.get('path')} does not exist")
            continue
        if f'"{label}"' not in src:
            out.append(f"{label}: {c.get('path')} carries no \"{label}\" literal, so it cannot select on it")
        cap_out, strands = cap_problems(label, c, src)
        out.extend(cap_out)
        if strands:
            cap_gaps.add(label)
        job = c.get("job", "")
        tmpl = templates.get(job)
        if tmpl is None:
            out.append(f"{label}: job {job} is not a committed com.kipi template")
            continue
        if "kipi-retired:" in tmpl:
            out.append(f"{label}: job {job} is retired")
        script = pathlib.Path(c["path"]).name
        verb = c.get("via")
        if verb:
            if f"kipi {verb}" not in tmpl or script not in kipi_case(read("kipi") or "", verb):
                out.append(f"{label}: {job} does not reach {script} through ./kipi {verb}")
        elif script not in tmpl:
            out.append(f"{label}: {job} ProgramArguments do not run {script}")
    for label in sorted(missing - set(missing_ceiling)):
        out.append(f"{label}: added to missing; the missing set may only shrink")
    for label in sorted(cap_gaps - set(cap_gap_ceiling)):
        out.append(f"{label}: its consumer stops at a per-ticket cap and the ticket is "
                   f"stranded there; the capped set may only shrink")
    return out


def _read_repo(rel: str):
    p = REPO / rel
    return p.read_text() if rel and p.is_file() else None


def _origin_missing():
    """The missing set on origin/main, or None when git cannot say."""
    try:
        text = subprocess.run(["git", "-C", str(REPO), "show", f"origin/main:{REGISTRY_REL}"],
                              capture_output=True, text=True, check=True).stdout
        rows = json.loads(text).get("labels") or {}
        return {k for k, v in rows.items() if "missing" in v}
    except (OSError, subprocess.CalledProcessError, ValueError):
        return None


# --- the real tree ----------------------------------------------------------------

def test_the_census_finds_the_labels_ready_refuses():
    refused = refused_labels(ready_source(WORKER.read_text()))
    # A floor, not the list: an empty census would pass every check below.
    assert {"needs-scope", "owner:sana"} <= set(refused), refused


def test_every_hold_label_maps_to_a_consumer():
    assert REGISTRY.exists(), f"{REGISTRY_REL} does not exist: no hold label maps to a consumer"
    registry = json.loads(REGISTRY.read_text())
    refused = refused_labels(ready_source(WORKER.read_text()))
    ceiling = MISSING_CEILING
    origin = _origin_missing()
    if origin is not None:
        ceiling = ceiling & origin
    assert problems(registry, refused, committed_templates(REPO), _read_repo, ceiling) == []


def test_the_registry_agrees_with_terminal_states():
    """Two registries name the same consumer job, or one of them is wrong."""
    registry = json.loads(REGISTRY.read_text())
    states = {r["id"]: r for r in json.loads((QDIR / "terminal-states.json").read_text())["states"]}
    for label, row in registry["labels"].items():
        sid = row.get("terminal_state")
        if not sid:
            continue
        lc = (states[sid].get("liveness_check") or {})
        assert lc.get("label") == row["consumer"]["job"], (label, sid, lc)


# --- the negative self-tests --------------------------------------------------

FIXTURE_READY = '''
PARK_LABEL = "parked"
def expired_park(i):
    labels = set()
    return PARK_LABEL in labels and True
def ready(i):
    labels = set()
    if "owner:sana" not in labels: return False
    if "needs-scope" in labels: return False
    if expired_park(i): return False
    return True
'''
FIXTURE_FILES = {
    "scripts/drafter.py": 'X = "needs-scope"\n',
    "scripts/sweep.py": 'X = "owner:sana"\n',
    "kipi": "  dor)\n    python3 scripts/drafter.py\n    ;;\n",
}
FIXTURE_TEMPLATES = {"com.kipi.dor": "<string>./kipi dor</string>",
                     "com.kipi.sweep": "<string>python3 scripts/sweep.py</string>"}


def fixture_registry():
    return {"labels": {
        "owner:sana": {"refused_when": "absent",
                       "consumer": {"path": "scripts/sweep.py", "job": "com.kipi.sweep"}},
        "needs-scope": {"refused_when": "present",
                        "consumer": {"path": "scripts/drafter.py", "job": "com.kipi.dor", "via": "dor"}},
        "parked": {"refused_when": "present",
                   "outside_consumer": {"repo": "r", "path": "p", "marker": "m", "job": "j", "owner": "o"}},
    }}


# The fixture keeps its own outside row (`parked`), so it carries its own allowlist and
# does not lean on the live one, which is empty since #663.
FIXTURE_OUTSIDE_ALLOWED = frozenset({"parked"})


def run_fixture(registry=None, src=FIXTURE_READY, templates=None, files=None,
                ceiling=frozenset(), cap_gap_ceiling=frozenset()):
    return problems(registry or fixture_registry(), refused_labels(src),
                    FIXTURE_TEMPLATES if templates is None else templates,
                    (files or FIXTURE_FILES).get, ceiling, FIXTURE_OUTSIDE_ALLOWED,
                    cap_gap_ceiling=cap_gap_ceiling)


def test_fixture_baseline_is_green():
    assert refused_labels(FIXTURE_READY) == {"owner:sana": "absent", "needs-scope": "present",
                                             "parked": "present"}
    assert run_fixture() == []


def test_a_new_refusal_with_no_row_goes_red():
    src = FIXTURE_READY.replace("    return True", '    if "hold:new" in labels: return False\n    return True')
    assert any("hold:new" in p and "no row" in p for p in run_fixture(src=src))


# --- round 1, major 1: the census was blind one block deep and through `not` ----

NESTED_READY = FIXTURE_READY.replace(
    "    return True",
    '    if i.get("x"):\n        if "hold:nested" in labels: return False\n    return True')

NOT_HELPER_READY = '''
PARK_LABEL = "parked"
def expired_park(i):
    labels = set()
    return PARK_LABEL in labels and True
def has_owner(i):
    labels = set()
    return "hold:viahelper" in labels
def ready(i):
    labels = set()
    if "owner:sana" not in labels: return False
    if "needs-scope" in labels: return False
    if expired_park(i): return False
    if not has_owner(i): return False
    return True
'''


def test_a_refusal_nested_one_block_deep_goes_red():
    """Observed red before the fix: the census returned only the three top-level
    labels and problems() came back []."""
    assert refused_labels(NESTED_READY).get("hold:nested") == "present"
    assert any("hold:nested" in p and "no row" in p for p in run_fixture(src=NESTED_READY))


def test_a_refusal_through_not_helper_goes_red():
    """Same red. `not` INVERTS the polarity too: refusing when the helper is false
    means the label holds the ticket by being ABSENT, so a row claiming `present`
    is wrong in the other direction."""
    assert refused_labels(NOT_HELPER_READY).get("hold:viahelper") == "absent"
    assert any("hold:viahelper" in p and "no row" in p for p in run_fixture(src=NOT_HELPER_READY))


def test_a_consumer_without_the_label_literal_goes_red():
    files = dict(FIXTURE_FILES, **{"scripts/drafter.py": "X = 1\n"})
    assert any("needs-scope" in p and "literal" in p for p in run_fixture(files=files))


def test_an_uninstalled_job_goes_red():
    templates = {"com.kipi.sweep": FIXTURE_TEMPLATES["com.kipi.sweep"]}
    assert any("com.kipi.dor" in p for p in run_fixture(templates=templates))


def test_a_retired_job_goes_red():
    templates = dict(FIXTURE_TEMPLATES, **{"com.kipi.sweep": "kipi-retired: 2026 python3 scripts/sweep.py"})
    assert any("retired" in p for p in run_fixture(templates=templates))


def test_a_job_that_does_not_run_the_consumer_goes_red():
    templates = dict(FIXTURE_TEMPLATES, **{"com.kipi.sweep": "<string>python3 other.py</string>"})
    assert any("do not run sweep.py" in p for p in run_fixture(templates=templates))


def test_a_via_hop_that_does_not_reach_the_consumer_goes_red():
    files = dict(FIXTURE_FILES, kipi="  dor)\n    python3 scripts/other.py\n    ;;\n")
    assert any("through ./kipi dor" in p for p in run_fixture(files=files))


def test_growing_missing_goes_red():
    reg = fixture_registry()
    reg["labels"]["needs-scope"] = {"refused_when": "present", "missing": {"ticket": "ASK-1"}}
    assert any("may only shrink" in p for p in run_fixture(registry=reg))
    assert run_fixture(registry=reg, ceiling=frozenset({"needs-scope"})) == []


def test_wrong_polarity_goes_red():
    reg = fixture_registry()
    reg["labels"]["owner:sana"]["refused_when"] = "present"
    assert any("refuses it when absent" in p for p in run_fixture(registry=reg))


def test_a_row_with_two_dispositions_goes_red():
    reg = fixture_registry()
    reg["labels"]["parked"]["missing"] = {"ticket": "ASK-2"}
    assert any("exactly one" in p for p in run_fixture(registry=reg))


def test_an_unlisted_outside_consumer_is_red():
    """PR #666 review, minor: five arbitrary strings turned a missing row green. On the
    fixture, never the live registry, so it holds when a real row changes (round 2)."""
    reg = fixture_registry()
    reg["labels"]["owner:sana"] = {"refused_when": "absent", "outside_consumer": {
        "repo": "nowhere", "path": "nothing", "marker": "none", "job": "a desk", "owner": "x"}}
    assert any("owner:sana: an outside consumer" in p for p in run_fixture(registry=reg))


def test_the_refuser_is_never_its_own_consumer():
    """PR #666 round 2, minor: the worker that refuses a label named as its consumer."""
    reg = fixture_registry()
    reg["labels"]["needs-scope"] = {"refused_when": "present", "refused_by": "scripts/worker.sh",
                                    "consumer": {"path": "scripts/worker.sh", "job": "com.kipi.dor"}}
    assert any("is the script that refuses it" in p for p in run_fixture(registry=reg))


# --- round 1, major 2: a consumer that stops after N attempts ------------------
# `every-terminal-state-needs-a-named-next-actor` (q-system/lessons, 2026-11-07):
# go cap by cap and ask what reads the outcome; a consumer must be code, never a
# label or an alert. linear-dor-drafter.py:1182-1193 keeps needs-scope ON at
# REDRAFT_CAP deliberately, so the row read as covered while the ticket was stranded.

CAPPED_FILES = dict(FIXTURE_FILES,
                    **{"scripts/drafter.py": 'REDRAFT_CAP = 3\nX = "needs-scope"\n'})


def _capped_registry(caps):
    reg = fixture_registry()
    reg["labels"]["needs-scope"]["consumer"]["caps"] = caps
    return reg


def test_an_unclassified_cap_in_a_consumer_goes_red():
    """Observed red before the fix: problems() was [] on a consumer that caps."""
    assert any("REDRAFT_CAP" in p and "needs-scope" in p
               for p in run_fixture(files=CAPPED_FILES))


def test_a_per_ticket_cap_with_no_after_cap_goes_red():
    reg = _capped_registry({"REDRAFT_CAP": {"per_ticket": True}})
    assert any("after_cap" in p for p in run_fixture(registry=reg, files=CAPPED_FILES))


def test_a_per_ticket_cap_past_the_ceiling_goes_red():
    reg = _capped_registry({"REDRAFT_CAP": {"per_ticket": True,
                                            "after_cap": {"ticket": "ASK-9", "what": "x"}}})
    assert any("stranded" in p and "may only shrink" in p
               for p in run_fixture(registry=reg, files=CAPPED_FILES))
    assert run_fixture(registry=reg, files=CAPPED_FILES,
                       cap_gap_ceiling=frozenset({"needs-scope"})) == []


def test_a_cap_classified_but_gone_from_the_source_goes_red():
    reg = _capped_registry({"GONE_CAP": {"per_ticket": False, "what": "batch size"}})
    assert any("GONE_CAP" in p and "no longer" in p
               for p in run_fixture(registry=reg, files=CAPPED_FILES))


def test_a_cap_declared_not_per_ticket_needs_a_reason():
    reg = _capped_registry({"REDRAFT_CAP": {"per_ticket": False}})
    assert any("not per-ticket" in p for p in run_fixture(registry=reg, files=CAPPED_FILES))


def test_the_live_needs_scope_row_owns_its_redraft_cap():
    """The one real capped consumer: its row says the cap strands the ticket and
    names the ticket that builds the exit (ASK-4092)."""
    caps = json.loads(REGISTRY.read_text())["labels"]["needs-scope"]["consumer"]["caps"]
    assert caps["REDRAFT_CAP"]["per_ticket"] is True
    assert re.fullmatch(r"ASK-\d+", caps["REDRAFT_CAP"]["after_cap"]["ticket"])
    assert "needs-scope" in CAP_GAP_CEILING


# --- the suite's own wiring ----------------------------------------------------

def _change_size():
    spec = importlib.util.spec_from_file_location(
        "change_size", REPO / "q-system/.q-system/scripts/change-size.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_suite_is_declared_to_run_on_every_pr():
    """PR #666 round 2, major: verify.sh --changed skips tests/ unless a file there
    changes, so a new refusal in linear-worker.sh went unchecked. The capability
    gate's always-run floor is `scans_the_tree(text) AND no covers` -- both halves,
    so the scanner property is asserted here too: strip the tree scan out of this
    file and it would fall off the floor silently."""
    frag = QDIR / "capability" / "expected_tests" / "q-system__.q-system__tests__test_hold_label_consumers.py.json"
    d = json.loads(frag.read_text())
    assert d["path"] == "q-system/.q-system/tests/test_hold_label_consumers.py"
    assert d["runner"] == "pytest" and "covers" not in d
    assert _change_size().scans_the_tree(pathlib.Path(__file__).read_text())


# --- the clocks ---------------------------------------------------------------
# A LABEL NEEDED A CONSUMER, A CLOCK NEEDED NOTHING (rca-waits-with-no-reason-2026-12-22).
# A hold written as `HOURS = 24` passed this file for six weeks: 45 tickets sat in one such
# line on 2026-12-22 with nobody on them. The census is read from the source, like the labels'.
# WHICH FILES, DECIDED BY CODE. A script holds or moves work through Linear, a pull request
# or the alert path, so every script whose text names one of those is read, comments included.
MOVES_WORK_RE = re.compile(r"linear|\bgh\b|pull request|slack-notify", re.I)
CLOCK_ASSIGN_RE = re.compile(
    r"^[ \t]*(?:(?:local|export|readonly|declare|typeset)\s+(?:-\w+\s+)*)?"
    r"([A-Za-z_]\w*)(?:[ \t]*:[^=\n]+)?[ \t]*=(?!=)([^\n]*)", re.M)
CLOCK_TUPLE_ASSIGN_RE = re.compile(
    r"^[ \t]*(?:(?:local|export|readonly|declare|typeset)\s+(?:-\w+\s+)*)?"
    r"([A-Za-z_]\w*(?:[ \t]*,[ \t]*[A-Za-z_]\w*)+)[ \t]*=(?!=)([^\n]*)", re.M)
NOT_A_HOLD_RE = re.compile("TIMEOUT", re.I)      # bounds one call, never a ticket
INLINE_RE = re.compile(r"timedelta\((?:hours|days|minutes|seconds)=\d+\)")
NO_INLINE = ("linear-sync.py", "ci-redrive.py", "review-redrive.py", "pr-owner.py",
             "pr-restack.py", "capability_block_expiry.py", "linear-dor-drafter.py",
             "linear-alert-triage.py", "stall-sweep.py", "linear-owner-sweep.py",
             "lane-mark.py", "spillover-linear-check.py", "linear-worker.sh")
# cap-ladder.py still has one 20h inline comparison. It is a real wait with a row,
# not a licence to add an unnamed one anywhere else.
REGISTERED_INLINE = ("cap-ladder.py",)
CLOCK_SUFFIXES = ("_hours", "_hrs", "_hr", "_h", "_days", "_d", "_minutes", "_mins",
                  "_min", "_m", "_seconds", "_secs", "_sec", "_s", "_ttl", "_age",
                  "_weeks", "_week", "_nights", "_night")
CLOCK_TOKENS = frozenset("""
    hours hrs days minutes mins seconds secs ttl age window grace delay hold wait stale expiry
    expires retention lookback deadline backoff quiet elapsed interval intervals cooldown within
    every period duration fresh freshness lifespan lifetime horizon span gap lag keep since after
    before recent baseline
""".split())
CLOCK_BARE = CLOCK_TOKENS | frozenset({"hour", "day", "minute", "second", "night", "week"})
RAW_TIME_NAMES = frozenset("""
    now time datetime date today timestamp ts epoch start started begin end elapsed age last
    since at expires expired deadline ctime mtime created updated
""".split())


def _clock_name(name: str) -> bool:
    low = name.lower().lstrip("_")
    if not low or NOT_A_HOLD_RE.search(low):
        return False
    if low in CLOCK_BARE:
        return True
    if any(token in CLOCK_TOKENS for token in low.split("_")):
        return True
    return any(low.endswith(suffix) for suffix in CLOCK_SUFFIXES)


# A NAME IS NOT ENOUGH, THE VALUE DECIDES (rca-clock-census-reads-names-2026-12-24). Until then
# any digit on the line made the name a clock: `wait = unlanded(path, hs[0], ref)` is a list of
# files, and its `0` took main down for 25 minutes. Three PRs in one hour paid with a row each.
# What cannot be read stays a clock, so an odd spelling asks for a row and never hides a limit.
TIME_WORDS = frozenset("now today timestamp elapsed deadline mtime ctime ts epoch age ttl "
                       "hour day minute second night week weeks nights "
                       "hours hrs days minutes mins seconds secs "
                       "interval intervals period duration cooldown lifetime lifespan".split())
COUNTS = frozenset({"len", "sum", "count", "index", "find", "rfind", "ord"})
SHELL_PYTHON_RES = (re.compile(r"<<'(?P<tag>PY\w*)'[^\n]*\n(?P<code>.*?)\n(?P=tag)\n", re.S),
                    re.compile(r"python3 -c '(?P<code>[^']*)'"))
SH_NUMBER_RE = re.compile(r"(?:(?<=:-)|(?<![\w$.&>{-]))\d[\d_.]*(?![\d_.]*>)")


def _time_word(name: str) -> bool:
    """A name that says a unit or the clock itself. `before`, `start` and `wait` say neither."""
    low = name.lower().lstrip("_")
    return any(t in TIME_WORDS for t in low.split("_")) or low.endswith(CLOCK_SUFFIXES)


def _time_value(node, unit=False, argument=False) -> bool:
    """True when this value is a time: a number, a timedelta, or something that uses the clock.

    `unit`: the name it is bound to says a duration itself. Then a value taken out of a list
    is a time too: `limit_s = float(sys.argv[6])` is a real limit that comes from the caller."""
    def any_of(nodes):
        return any(_time_value(n, unit, argument) for n in nodes if n is not None)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):      # "3600" is a time only as somebody's default
            return argument and bool(re.fullmatch(r"\s*\d[\d_.]*\s*", node.value)) \
                and bool(re.search("[1-9]", node.value))
        return isinstance(node.value, (int, float)) and not isinstance(node.value, bool) \
            and node.value != 0
    if isinstance(node, ast.JoinedStr):
        return False
    if isinstance(node, ast.Name):
        return _time_word(node.id)
    if isinstance(node, ast.Attribute):
        return _time_word(node.attr) or any_of([node.value])
    if isinstance(node, ast.Subscript):      # the index is a place, never a duration
        key = node.slice
        return (unit and not isinstance(key, ast.Slice)) or (isinstance(key, ast.Constant) and isinstance(key.value, str) and _time_word(key.value)) \
            or (isinstance(node.value, (ast.Name, ast.Attribute)) and any_of([node.value]))
    if isinstance(node, ast.Call):
        called = getattr(node.func, "id", getattr(node.func, "attr", ""))
        if called in COUNTS:
            return False
        if called == "timedelta" or _clock_expression(node):
            return True
        receiver = [node.func.value] if isinstance(node.func, ast.Attribute) else []
        return any_of(receiver) or any(
            _time_value(a, unit, True) for a in [*node.args, *(k.value for k in node.keywords)])
    if isinstance(node, ast.BinOp):
        counted = any(isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", ""))
                      in COUNTS for n in (node.left, node.right))
        return not (counted and isinstance(node.op, (ast.Add, ast.Sub))) and any_of([node.left, node.right])
    if isinstance(node, ast.UnaryOp):
        return any_of([node.operand])
    if isinstance(node, ast.BoolOp):
        return any_of(node.values)
    if isinstance(node, ast.IfExp):
        return any_of([node.body, node.orelse])
    if isinstance(node, ast.Compare):
        return any_of([node.left, *node.comparators])
    if isinstance(node, ast.Dict):
        return any_of(node.values)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any_of(node.elts)
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        return any_of([node.elt])
    if isinstance(node, ast.DictComp):
        return any_of([node.value])
    if isinstance(node, ast.Lambda):
        return any_of([node.body])
    return True


def _python_values(text: str) -> dict:
    """(line, name) -> the values bound there: assignments, keyword arguments, defaults."""
    out: dict = {}
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out

    def bind(target, value):
        if isinstance(target, ast.Name):
            out.setdefault((target.lineno, target.id), []).append(value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            same = isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts)
            for i, part in enumerate(target.elts):
                bind(part, value.elts[i] if same else value)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                bind(target, node.value)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            bind(node.target, node.value)
        elif isinstance(node, ast.keyword) and node.arg:
            out.setdefault((node.lineno, node.arg), []).append(node.value)
        elif isinstance(node, ast.arguments):
            plain = [*node.posonlyargs, *node.args]
            pairs = [*zip(plain[len(plain) - len(node.defaults):], node.defaults),
                     *zip(node.kwonlyargs, node.kw_defaults)]
            for arg, value in pairs:
                if value is not None:
                    out.setdefault((arg.lineno, arg.arg), []).append(value)
    return out


def _shell_word(rhs: str) -> str:
    """The assigned word alone: what follows it on the line is another command."""
    open_, i = [], 0
    while i < len(rhs):
        c, top = rhs[i], open_[-1] if open_ else ""
        if c == "\\":
            i += 1
        elif top == "'":
            if c == "'":
                open_.pop()
        elif c == top:
            open_.pop()
        elif c == '"' or (c == "'" and top != '"'):
            open_.append(c)
        elif c == "(" and (top != '"' or rhs[i - 1:i] == "$"):
            open_.append(")")
        elif not open_ and (c.isspace() or c in ";&|"):
            return rhs[:i]
        i += 1
    return rhs


def _shell_time_value(name: str, rhs: str) -> bool:
    # `secs="$1"` is the limit of both watchdogs: the name says it, the value is the caller's.
    if _time_word(name) or rhs[:1].isspace():       # a space after `=`: python nobody could parse
        return True
    value = re.sub(r"\$\{\w+:\d+(?::\d+)?\}", "", _shell_word(rhs))    # ${head:0:12} cuts a text
    if re.search(r"\bdate\b", value) or any(re.search("[1-9]", n) for n in SH_NUMBER_RE.findall(value)):
        return True
    return any(_time_word(n) for n in re.findall(r"\$\{?([A-Za-z_]\w*)", value))


def clocks_in(text: str, python: bool = False) -> set:
    out = set()
    bindings = _python_values(text) if python else {}
    for block in () if python else (b for rx in SHELL_PYTHON_RES for b in rx.finditer(text)):
        above = text.count("\n", 0, block.start("code"))
        bindings.update({(line + above, name): v
                         for (line, name), v in _python_values(block.group("code")).items()})

    def is_time(name, at, rhs):
        bound = bindings.get((text.count("\n", 0, at) + 1, name))
        if bound is None:
            return python or _shell_time_value(name, rhs)
        return any(_time_value(v, _time_word(name)) for v in bound)
    for match in CLOCK_ASSIGN_RE.finditer(text):
        name, rhs = match.group(1), match.group(2)
        if "timedelta(" in rhs.replace(" ", "") or (
                _clock_name(name) and re.search(r"\d", rhs) and is_time(name, match.start(1), rhs)):
            out.add(name)
    for match in CLOCK_TUPLE_ASSIGN_RE.finditer(text):
        names = [n.strip() for n in match.group(1).split(",")]
        values = [v.strip() for v in match.group(2).split(",")]
        pairs = zip(names, values) if len(names) == len(values) else (
            (name, match.group(2)) for name in names)
        for name, rhs in pairs:
            if _clock_name(name) and re.search(r"\d", rhs) and is_time(name, match.start(1), " " + rhs):
                out.add(name)
    return out


def _seconds(node):
    """The numeric seconds of a literal duration expression, or None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
            and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        value = _seconds(node.operand)
        return -value if value is not None else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Add, ast.Sub, ast.Div, ast.FloorDiv)):
        left, right = _seconds(node.left), _seconds(node.right)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        return left / right if isinstance(node.op, ast.Div) else left // right
    if not isinstance(node, ast.Call):
        return None
    is_delta = (isinstance(node.func, ast.Name) and node.func.id == "timedelta") or (
        isinstance(node.func, ast.Attribute) and node.func.attr == "timedelta")
    if not is_delta:
        return None
    units = {"seconds": 1, "minutes": 60, "hours": 3600, "days": 86400, "weeks": 604800}
    total = 0.0
    for i, arg in enumerate(node.args[:7]):
        value = _seconds(arg)
        if value is None:
            return None
        if i == 0:
            total += value * 86400
        elif i == 1:
            total += value
        elif i == 2:
            total += value / 1000000
        elif i == 3:
            total += value / 1000
        elif i == 4:
            total += value * 60
        elif i == 5:
            total += value * 3600
        else:
            total += value * 604800
    for kw in node.keywords:
        value = _seconds(kw.value)
        if kw.arg not in units or value is None:
            return None
        total += value * units[kw.arg]
    return total


def _clock_expression(node) -> bool:
    if isinstance(node, ast.Name):
        return node.id.lower() in RAW_TIME_NAMES or _clock_name(node.id)
    if isinstance(node, ast.Attribute):
        return (node.attr.lower() in RAW_TIME_NAMES or _clock_name(node.attr)
                or _clock_expression(node.value))
    if isinstance(node, ast.Subscript):
        if _clock_expression(node.value):
            return True
        sl = node.slice
        if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
            return sl.value.lower() in RAW_TIME_NAMES or _clock_name(sl.value)
        return False
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name):
            return node.func.id in {"time", "monotonic", "now", "today", "utcnow", "timedelta"}
        if isinstance(node.func, ast.Attribute):
            return node.func.attr in {"time", "monotonic", "total_seconds", "timestamp",
                                      "now", "today", "utcnow", "timedelta"}
        return False
    if isinstance(node, (ast.BinOp, ast.UnaryOp)):
        return any(_clock_expression(child) for child in ast.iter_child_nodes(node))
    return False


def _raw_clock_comparisons(src: str) -> set:
    """A comparison against a literal number of seconds, named or built inline."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        try:
            tree = ast.parse(textwrap.dedent(src).rstrip() + "\n    pass\n")
        except SyntaxError:
            return set()
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        for op, right in zip(node.ops, node.comparators):
            if not isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                continue
            for clock_side, number_side in ((node.left, right), (right, node.left)):
                seconds = _seconds(number_side)
                if seconds is None or seconds < 30 or not _clock_expression(clock_side):
                    continue
                expression = " ".join(ast.unparse(node).split())
                if NOT_A_HOLD_RE.search(expression):
                    continue
                digest = hashlib.sha1(expression.encode()).hexdigest()[:10]
                out.add(f"raw-{digest}")
    return out


def _python_blocks(rel: str, text: str) -> list:
    if rel.endswith(".py"):
        return [text]
    return re.findall(r"<<'PY'\n(.*?)\nPY\n", text, flags=re.S)


@functools.lru_cache(maxsize=None)          # one test asks about the same 200 scripts 20 times
def clock_observations(rel: str, text: str) -> frozenset:
    name = pathlib.PurePosixPath(rel).name
    found = {f"{name}:{clock}" for clock in clocks_in(text, rel.endswith(".py"))}
    for block in _python_blocks(rel, text):
        found.update(f"{name}:{raw}" for raw in _raw_clock_comparisons(block))
    return frozenset(found)


def clock_problems(sources: dict, table: dict) -> list:
    seen = set()
    for rel, text in sources.items():
        if MOVES_WORK_RE.search(text):
            seen.update(clock_observations(rel, text))
    out = [f"{k}: a wait with no row in `clocks`; name its reason and what ends it, or remove it"
           for k in sorted(seen - set(table))]
    out += [f"{k}: a `clocks` row whose constant is gone; delete the row"
            for k in sorted(set(table) - seen)]
    for k, row in sorted(table.items()):
        if not isinstance(row.get("holds"), bool) or not (row.get("reason") or "").strip() \
                or not (row.get("clears_on") or "").strip():
            out.append(f"{k}: a row needs holds, reason and clears_on")
    return out


def _clock_sources() -> dict:
    """Every script but the tests, unfiltered: clock_problems() decides which hold work."""
    scripts = QDIR / "scripts"
    out = {"kipi-dispatch.sh": (REPO / "kipi-dispatch.sh").read_text(encoding="utf-8")}
    for p in sorted(scripts.rglob("*")):
        inner = p.relative_to(scripts).parts[:-1]
        if p.suffix in (".py", ".sh") and not {"test", "tests", "fixtures"} & set(inner) \
                and not re.match(r"test[-_]", p.name):
            out[p.relative_to(REPO).as_posix()] = p.read_text(encoding="utf-8", errors="replace")
    return out


def event_hold_problems(rows: list) -> list:
    """A hold that waits on an event has no constant, so its own line is the proof it exists."""
    out = []
    for i, r in enumerate(rows):
        f = QDIR / "scripts" / str(r.get("file"))
        if not f.is_file() or not r.get("says") or r["says"] not in f.read_text(encoding="utf-8"):
            out.append(f"event_holds[{i}]: {r.get('file')} no longer prints {r.get('says')!r}; delete or fix the row")
        if not (r.get("reason") or "").strip() or not (r.get("clears_on") or "").strip():
            out.append(f"event_holds[{i}]: a row needs reason and clears_on")
    return out


def test_every_event_hold_names_its_reason_and_what_ends_it():
    rows = json.loads(REGISTRY.read_text())["event_holds"]
    assert rows and event_hold_problems(rows) == []
    assert event_hold_problems([dict(rows[0], says="a line no script prints")])
    assert event_hold_problems([dict(rows[0], clears_on=" ")])


def test_every_clock_names_its_reason_and_what_ends_it():
    assert clock_problems(_clock_sources(), json.loads(REGISTRY.read_text())["clocks"]) == []


def test_a_new_clock_with_no_row_goes_red():
    table = json.loads(REGISTRY.read_text())["clocks"]
    src = _clock_sources()
    src["q-system/.q-system/scripts/cap-ladder.py"] += "\nHANDLED_HOURS = 20\n"
    assert any("cap-ladder.py:HANDLED_HOURS" in p for p in clock_problems(src, table))
    for name in ("GRACE_SECONDS", "LANE_GRACE_MINUTES", "ABANDON_AFTER_S", "RETRY_H"):
        lane = "q-system/.q-system/scripts/lane-mark.py"
        more = dict(src, **{lane: src[lane] + f"\n{name} = 86400\n"})
        assert any(f"lane-mark.py:{name}:" in p for p in clock_problems(more, table)), name
    row = dict(table, **{"cap-ladder.py:HANDLED_HOURS": {"holds": True, "reason": "", "clears_on": "20h"}})
    assert any("needs holds, reason" in p for p in clock_problems(src, row))


def test_a_clock_is_found_without_an_uppercase_unit_name():
    table = json.loads(REGISTRY.read_text())["clocks"]
    rel = "q-system/.q-system/scripts/a-script-written-tomorrow.py"
    planted = (
        "hold_hours = 20",
        "GRACE = 86400",
        "grace = 20 * 3600",
        "HOLD_SECONDS = timedelta(seconds=72000)",
        "hold_window = timedelta(seconds=72000)",
        "GRACE = timedelta(seconds=72000)",
        "CAP_RATE_WEEKS = 4",
        "START_UNREACHABLE_REPING_NIGHTS = 7",
        "MAX_TURNS, REVIEW_SECONDS, COMMAND_SECONDS, OUTPUT_CAP = 70, 2100, 180, 14000",
        "if age_seconds > 72000:",
        "if time.time() - last_run > 86400:",
        "if now - datetime.fromisoformat(row['last_at']) < timedelta(seconds=72000):",
    )
    for line in planted:
        src = {rel: "# a Linear ticket\n" + line + "\n"}
        assert any("a wait with no row" in p for p in clock_problems(src, {})), line


# Most of these lines stood in scripts or open pull requests on 2026-12-24.
REAL_LIMITS = {
    "py": ("RCA_WORKER_RUN_STALE_SECS = 1800",
           "MAX_GREEN_AGE_DAYS = 7",
           "DAILY_HUNG_S = 4 * 3600",
           "deadline = time.monotonic() + max(0, wait_seconds)",
           "since = time.time() - limits[0]",
           'SETTLE_S = int(os.environ.get("KIPI_SETTLE_S", str(24 * 3600)))',
           'WAIT = int(os.environ.get("KIPI_WAIT", "90"))',
           "SEND_LOCK_WAIT_S = int(os.environ.get('CAP_LADDER_SEND_WAIT_S') or 90)",
           'JOB_CADENCE_H = {"com.kipi.linear-alert-triage": 4}',
           "BACKOFF = [60, 300, 900]",
           "wait = backoff(3)",
           "fresh = now - float(snap.get('at', 0)) < STALE_HOURS * 3600",
           "limit_s = float(sys.argv[6])",
           "def f(hold=20): pass\nx = dict(\n    hold=20)"),
    "sh": ('PAGE_TTL="${KIPI_JOB_PIN_PAGE_TTL:-86400}"',
           'HOLD="${KIPI_HOLD:-3600}"',
           "MIN_AGE_S=$((MIN_AGE_H * 3600))",
           "GRACE=600; other=1",
           "limit_s = float(sys.argv[6])",
           'run_bounded() {\n    local secs="$1"; shift',
           'INTERVAL="$(plutil -extract StartInterval raw -o - "$PLIST" 2>/dev/null || echo 0)"',
           "python3 - <<'PY'\nlimit_s = float(sys.argv[6])\nPY",
           "python3 - <<'PY'\nhold = 20\nPY",
           "python3 -c '\nhold = 20\nprint(hold)'",
           'HOLD="$KEEP_SECONDS"   # ASK-7844',
           'BUILD_SECONDS="$TIMEOUT_SECONDS"   # ends before it (ASK-7844)'),
}
NO_LIMITS = {
    "py": ("wait = unlanded(path, hs[0], ref)",
           'wait = f"rework on {head[:10]} was taken at this head"',
           "before = int(states.get(key, 0) or 0)",
           "own_before = max(0, int(own_used))",
           "own_before = 0",
           'after = text.index("x") + 1',
           "after = max(0, before + sign)",
           "before = int(groups.get(klass, 0))",
           "check_minutes = 0.0",
           'before = line[i - 1] if i else " "',
           'STALE_WORDS = ("failed", "exit 1")'),
    "sh": ('before="$(tree_fingerprint "$TREE")"; after="$(x 2)" 2>/dev/null',
           'before="$(git rev-parse --short HEAD 2>/dev/null)" || exit 1',
           'BEFORE="$(python3 "$LEDGER" get "$ISSUE" count 0 2>/dev/null || echo "?")"',
           'since="${head:0:12}"',
           "python3 - <<'PY'\nfresh = [] if sys.argv[4] == \"1\" else [r for r in rows]\nPY",
           "x=$(python3 -c 'import sys\nfresh = [] if sys.argv[4] == \"1\" else rows[0]\nprint(fresh)')"),
}


def _planted(kind, line):
    rel = f"q-system/.q-system/scripts/a-script-written-tomorrow.{kind}"
    return clock_problems({rel: "# a Linear ticket\n" + line + "\n"}, {})


def test_a_limit_from_a_real_pull_request_still_needs_its_row():
    missed = [line for kind, lines in REAL_LIMITS.items() for line in lines
              if not any("a wait with no row" in p for p in _planted(kind, line))]
    assert missed == []


def test_a_list_a_text_a_count_or_a_zero_is_no_clock():
    wrong = {line: _planted(kind, line) for kind, lines in NO_LIMITS.items() for line in lines}
    assert {line: found for line, found in wrong.items() if found} == {}


def test_code_that_cannot_be_read_stays_a_clock():
    assert _planted("py", "wait = pick(hs[0]\nthis is no python")


def test_week_night_and_tuple_clocks_accept_their_truthful_rows():
    rel = "q-system/.q-system/scripts/a-script-written-tomorrow.py"
    text = ("# a Linear ticket\n"
            "CAP_RATE_WEEKS = 4\n"
            "START_UNREACHABLE_REPING_NIGHTS = 7\n"
            "MAX_TURNS, REVIEW_SECONDS, COMMAND_SECONDS, OUTPUT_CAP = 70, 2100, 180, 14000\n")
    found = clock_observations(rel, text)
    expected = {f"a-script-written-tomorrow.py:{name}" for name in
                ("CAP_RATE_WEEKS", "START_UNREACHABLE_REPING_NIGHTS",
                 "REVIEW_SECONDS", "COMMAND_SECONDS")}
    assert expected <= found
    assert "a-script-written-tomorrow.py:MAX_TURNS" not in found
    table = {key: {"holds": False, "reason": "x", "clears_on": "y"} for key in found}
    assert clock_problems({rel: text}, table) == []


def test_two_hour_jobs_keep_their_consumers_on_the_two_hour_cadence():
    spec = importlib.util.spec_from_file_location(
        "heartbeat_cadence", QDIR / "scripts" / "heartbeat.py")
    hb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hb)
    jobs = json.loads((QDIR / "heartbeat-jobs.json").read_text())["jobs"]
    now = hb._parse_time("2026-12-24T05:00:00Z")
    row = {"at": "2026-12-24T00:00:00Z", "in": 1, "done": 1, "queue": 0,
           "starved_streak": 0}
    for name in ("linear-dor", "linear-alert-triage"):
        assert jobs[name]["period_hours"] == 2
        assert [v["kind"] for v in hb.evaluate(
            {name: row}, {"jobs": {name: jobs[name]}}, now)] == ["missing"]

    spec = importlib.util.spec_from_file_location(
        "job_effect_cadence", QDIR / "scripts" / "job_effect.py")
    je = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(je)
    job = je.load_config()["jobs"]["com.kipi.linear-dor"]
    assert job["interval_s"] == 7200
    receipt = {"planned": 8, "done": 8, "_ts": now - timedelta(hours=7)}
    assert je.evaluate("com.kipi.linear-dor", job, [receipt], now)[0] == "RED"


def test_an_hour_constant_in_a_file_nobody_listed_goes_red():
    """Red on the first cut: it read 16 files by name, at column 0 only."""
    table, src = json.loads(REGISTRY.read_text())["clocks"], _clock_sources()
    rel = "q-system/.q-system/scripts/%s"
    for line in ("PLANTED_HOLD_HOURS = 20", "    PLANTED_HOLD_HOURS = 20",
                 "PLANTED_HOLD_HOURS: int = 20", "  local PLANTED_HOLD_HOURS=20",
                 "PLANTED_HOLD_HOURS = timedelta(hours=20)"):
        for name in ("review-outcome-watch.py", "a-script-written-tomorrow.py"):
            more = dict(src)
            more[rel % name] = more.get(rel % name, "# comments on a Linear ticket\n") + f"\n{line}\n"
            assert any(f"{name}:PLANTED_HOLD_HOURS" in p
                       for p in clock_problems(more, table)), (name, line)
    grace = dict(src, **{rel % "tomorrow.py": "# gh pr\nGRACE = timedelta(hours=20)\n"})
    assert any("tomorrow.py:GRACE" in p for p in clock_problems(grace, table))
    quiet = dict(src, **{rel % "tomorrow.py": "PLANTED_HOLD_HOURS = 20\n"})
    assert clock_problems(quiet, table) == []


def test_no_mover_holds_on_an_inline_clock():
    """The 20h memory was inline, so a census of names alone misses its return."""
    for name in NO_INLINE:
        assert INLINE_RE.findall((QDIR / "scripts" / name).read_text(encoding="utf-8")) == [], name
    table = json.loads(REGISTRY.read_text())["clocks"]
    for name in REGISTERED_INLINE:
        rel = f"q-system/.q-system/scripts/{name}"
        assert clock_observations(rel, (REPO / rel).read_text(encoding="utf-8")) <= set(table), name


def test_the_changed_schedules_run_every_2h():
    for name in ("com.kipi.linear-dor.plist", "com.kipi.linear-alert-triage.plist",
                 "com.kipi.owner-assaf-route.plist"):
        text = (QDIR / "scripts" / name).read_text(encoding="utf-8")
        assert "<key>StartInterval</key><integer>7200</integer>" in text, name
        assert "<key>StartCalendarInterval</key>" not in text, name


def test_a_changed_pinned_schedule_is_reinstalled_by_the_stall_check():
    spec = importlib.util.spec_from_file_location(
        "stall_check_from_hold_census", QDIR / "scripts" / "stall-check.py")
    sc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sc)

    class Health:
        def _disabled_labels(self):
            return set()

        def plist_drift_findings(self):
            return [{"subject": "com.kipi.linear-dor", "title": "installed job drifted",
                     "body": "x"}]

        def heal_plist_drift(self, found):
            return [], [f["subject"] for f in found]

    lines, left = sc.schedule_drift(True, Health(), {"com.kipi.linear-dor"})
    assert left == [] and lines == [
        "REINSTALLED com.kipi.linear-dor: its installed plist was not main's (ASK-7914)"]

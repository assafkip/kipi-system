#!/usr/bin/env python3
"""ASK-4382: a founder ruling line must name the code that enforces it.

Founder, 2026-11-10, verbatim: "What R that represents a decision I made. Must be
enforced in code. That's a Kippy level decision". RULE-2026-11-08-CODE covered rule
FILES only; rule_gate.py had no check for the `RULING: R-NN | date | type | "verbatim"`
lines a case keeps in canonical/scope.md, and a press-document ruling that lived only in
prose was broken the same day.

The gate runs the way the hook runs it (JSON on stdin, HOME swapped to a sandbox), through
the Sandbox from test_rule_gate_tree_scope.py, which sits outside temp space so a
positive case is not vacuous. Fixtures name no real case, client or machine.
"""
import json
import os
import subprocess
import sys

from test_rule_gate_tree_scope import sb, tok  # noqa: F401  (sb is a pytest fixture)

SCOPE = os.path.join("canonical", "scope.md")


def ruling(n, text="no contact with anyone outside the case"):
    return f'RULING: R-{n:02d} | 2026-11-10 | scope | "{text}"\n'


def case_repo(sb, t, scope_text, extra=None):
    """A repo whose case folder is case-<t>, with a tracked test that names case-<t>:R-01."""
    case = f"case-{t}"
    files = {os.path.join(case, SCOPE): scope_text,
             os.path.join("tests", f"test_case_{t}.py"): f"# holds {case}:R-01\n"}
    files.update(extra or {})
    root = sb.repo(f"cases-{t}", files, sb.h("projects", f"cases-{t}"))
    return root, case


def edit(sb, root, case, old, new):
    path = os.path.join(root, case, SCOPE)
    out = sb.run("PreToolUse", root, tool="Edit",
                 tool_input={"file_path": path, "old_string": old, "new_string": new})
    return out


def denied(out):
    for line in out.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        hs = d.get("hookSpecificOutput") or {}
        if hs.get("permissionDecision") == "deny":
            return hs.get("permissionDecisionReason") or "denied"
    return None


HEAD = "# Scope\n\n"


def test_a_new_ruling_with_no_enforcer_is_refused(sb):
    t = tok()
    root, case = case_repo(sb, t, HEAD)
    why = denied(edit(sb, root, case, HEAD, HEAD + ruling(1)))
    assert why and "R-01" in why, f"a ruling with no enforcer was allowed: {why}"


def test_a_new_ruling_with_a_wired_enforcer_that_names_it_passes(sb):
    t = tok()
    root, case = case_repo(sb, t, HEAD)
    new = HEAD + ruling(1) + f"ENFORCED-BY: R-01 | tests/test_case_{t}.py\n"
    assert denied(edit(sb, root, case, HEAD, new)) is None


def test_an_enforcer_that_does_not_contain_the_case_qualified_id_is_refused(sb):
    t = tok()
    # A bare R-01 proves nothing: ruling ids restart at R-01 in every case.
    root, case = case_repo(sb, t, HEAD, {os.path.join("tests", f"test_other_{t}.py"): "# R-01\n"})
    new = HEAD + ruling(1) + f"ENFORCED-BY: R-01 | tests/test_other_{t}.py\n"
    why = denied(edit(sb, root, case, HEAD, new))
    assert why and "does not contain" in why, why


def test_an_enforcer_that_is_not_wired_is_refused(sb):
    t = tok()
    # Contains the id, is code, but is neither a tracked test nor a hook nor a plist.
    root, case = case_repo(sb, t, HEAD, {os.path.join("lib", f"helper_{t}.py"): f"# case-{t}:R-01\n"})
    new = HEAD + ruling(1) + f"ENFORCED-BY: R-01 | lib/helper_{t}.py\n"
    why = denied(edit(sb, root, case, HEAD, new))
    assert why and "wired" in why, why


def test_unenforced_with_a_reason_passes_and_a_short_reason_is_refused(sb):
    t = tok()
    root, case = case_repo(sb, t, HEAD)
    ok = HEAD + ruling(1) + "UNENFORCED: R-01 | needs a human read of each outbound message\n"
    assert denied(edit(sb, root, case, HEAD, ok)) is None
    short = HEAD + ruling(1) + "UNENFORCED: R-01 | later\n"
    assert denied(edit(sb, root, case, HEAD, short))


def test_an_untouched_existing_ruling_is_debt_not_a_refusal(sb):
    t = tok()
    old = HEAD + ruling(1) + "\nNotes.\n"
    root, case = case_repo(sb, t, old)
    assert denied(edit(sb, root, case, "Notes.", "Notes, revised.")) is None


def test_changing_an_existing_ruling_makes_it_new(sb):
    t = tok()
    root, case = case_repo(sb, t, HEAD + ruling(1))
    why = denied(edit(sb, root, case, "outside the case", "outside the case or the press"))
    assert why and "R-01" in why, why


def test_dropping_a_declaration_is_refused(sb):
    t = tok()
    decl = "UNENFORCED: R-01 | needs a human read of each outbound message\n"
    root, case = case_repo(sb, t, HEAD + ruling(1) + decl)
    why = denied(edit(sb, root, case, decl, ""))
    assert why and "drops" in why, why


DECLARED = HEAD + ruling(1) + "UNENFORCED: R-01 | needs a human read of each outbound message\n"


def test_a_malformed_companion_is_refused_not_skipped(sb):
    # R-01 is declared, so only the near-miss line can cause the refusal (PR #1187 review,
    # minor 1: the old fixture was refused for R-01's missing companion instead).
    t = tok()
    root, case = case_repo(sb, t, DECLARED)
    new = DECLARED + f"Enforced by: R-02 tests/test_case_{t}.py\n"
    why = denied(edit(sb, root, case, DECLARED, new))
    assert why and "malformed" in why, why


def test_a_bulleted_or_bolded_ruling_is_refused_not_skipped(sb):
    t = tok()
    root, case = case_repo(sb, t, DECLARED)
    for line in ("- " + ruling(2), "**RULING:** R-02 | 2026-11-10 | scope | \"x\"\n"):
        why = denied(edit(sb, root, case, DECLARED, DECLARED + line))
        assert why and "malformed" in why, (line, why)


def test_report_on_a_tree_with_no_scope_file_is_not_clean(sb):
    t = tok()
    root, _ = case_repo(sb, t, HEAD)
    r = subprocess.run([sys.executable, sb.gate, "--rulings", os.path.join(root, "tests")],
                       capture_output=True, text=True, env=sb.env, cwd=root, timeout=120)
    assert r.returncode == 2 and "NONE" in r.stdout, r.stdout + r.stderr


def test_a_ruling_outside_canonical_scope_is_not_judged(sb):
    t = tok()
    root, case = case_repo(sb, t, HEAD, {"notes.md": HEAD})
    out = sb.run("PreToolUse", root, tool="Edit",
                 tool_input={"file_path": os.path.join(root, "notes.md"),
                             "old_string": HEAD, "new_string": HEAD + ruling(1)})
    assert denied(out) is None


def test_report_lists_every_ruling_and_exits_1_on_a_fail(sb):
    t = tok()
    text = (HEAD + ruling(1) + f"ENFORCED-BY: R-01 | tests/test_case_{t}.py\n"
            + ruling(2) + "UNENFORCED: R-02 | needs a human read of each outbound message\n"
            + ruling(3) + ruling(4) + "ENFORCED-BY: R-04 | tests/missing.py\n")
    root, case = case_repo(sb, t, text)
    r = subprocess.run([sys.executable, sb.gate, "--rulings", root], capture_output=True,
                       text=True, env=sb.env, cwd=root, timeout=120)
    assert r.returncode == 1, r.stdout + r.stderr
    rows = {ln.split()[1]: ln.split()[0] for ln in r.stdout.splitlines() if ln.startswith(("ENFORCED", "UNENFORCED", "DEBT", "FAIL"))}
    assert rows == {f"{case}:R-01": "ENFORCED", f"{case}:R-02": "UNENFORCED",
                    f"{case}:R-03": "DEBT", f"{case}:R-04": "FAIL"}, r.stdout

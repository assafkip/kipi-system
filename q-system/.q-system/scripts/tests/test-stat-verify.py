#!/usr/bin/env python3
"""
End-to-end tests for stat-verify.py. Covers hook-mode payloads, JSON content
walks, opt-out tags, scope, and registry lookup. Runnable standalone:

    python3 q-system/.q-system/scripts/tests/test-stat-verify.py

Exits 0 if all tests pass, 1 otherwise. Self-contained — uses tmp_paths, no
pytest dependency, no network.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "stat-verify.py"


def run_hook(payload: dict, extra_env: dict | None = None) -> tuple[int, str, str]:
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        ["python3", str(SCRIPT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
    )
    return proc.returncode, proc.stdout, proc.stderr


def run_cli(file_path: str) -> tuple[int, str, str]:
    proc = subprocess.run(
        ["python3", str(SCRIPT), file_path],
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stdout, proc.stderr


def make_instance(tmp_path: Path, stat_overrides: list | None = None) -> Path:
    """Create a fake instance-shaped tree with canonical/stat-registry.json."""
    canonical = tmp_path / "canonical"
    canonical.mkdir(parents=True)
    bus = tmp_path / ".q-system" / "agent-pipeline" / "bus" / "2026-05-21"
    bus.mkdir(parents=True)
    registry = {
        "version": 1,
        "stats": stat_overrides or [
            {
                "id": "siem-attack",
                "approved_numerics": ["21%", "90%", "90%+", "79%"],
                "canonical_phrasings": [
                    "SIEMs cover 21% of ATT&CK",
                    "data for 90%",
                    "missing 79% of ATT&CK",
                ],
            },
            {
                "id": "handoffs",
                "approved_numerics": ["42", "7", "6"],
                "canonical_phrasings": ["42 handoffs", "7 input types", "6 teams"],
            },
            {
                "id": "demo-spec",
                "approved_numerics": ["60+", "11", "40 seconds"],
                "canonical_phrasings": ["60+ artifacts", "11 team folders", "40 seconds"],
            },
        ],
    }
    (canonical / "stat-registry.json").write_text(json.dumps(registry))
    return bus


def test_in_scope_bus_content_with_bad_stat_blocks(tmp_path: Path) -> None:
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    target.write_text(json.dumps({
        "x_thread": ["SIEMs are missing 76% of ATT&CK coverage."],
    }))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    }
    rc, out, err = run_hook(payload)
    assert rc == 2, f"expected exit 2, got {rc}; stderr={err}"
    assert "76%" in err, f"expected '76%' in stderr; got: {err!r}"


def test_in_scope_bus_content_with_canonical_stat_passes(tmp_path: Path) -> None:
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    target.write_text(json.dumps({
        "x_thread": [
            "SIEMs cover 21% of ATT&CK techniques despite having data for 90%.",
            "42 handoffs across 6 teams.",
        ],
    }))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    }
    rc, _, err = run_hook(payload)
    assert rc == 0, f"expected exit 0, got {rc}; stderr={err}"


def test_unvalidated_tag_allows_unknown_stat(tmp_path: Path) -> None:
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    target.write_text(json.dumps({
        "linkedin_draft": "Something something 999% improvement {{UNVALIDATED}}.",
    }))
    payload = {
        "tool_name": "Edit",
        "tool_input": {"file_path": str(target)},
    }
    rc, _, err = run_hook(payload)
    assert rc == 0, f"expected exit 0, got {rc}; stderr={err}"


def test_skip_marker_bypasses_entire_file(tmp_path: Path) -> None:
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    target.write_text(json.dumps({
        "_note": "stat-verify-skip",
        "x_thread": ["76% of nonsense", "another 88% claim"],
    }))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    }
    rc, _, err = run_hook(payload)
    assert rc == 0, f"expected exit 0, got {rc}; stderr={err}"


def test_metadata_bus_file_out_of_scope(tmp_path: Path) -> None:
    bus = make_instance(tmp_path)
    target = bus / "_meta.json"
    target.write_text(json.dumps({"x_thread": ["76% bogus"]}))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    }
    rc, _, err = run_hook(payload)
    assert rc == 0, f"expected exit 0 (metadata out of scope), got {rc}; stderr={err}"


def test_non_content_fields_ignored(tmp_path: Path) -> None:
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    # 76% lives only in a non-content key — should be ignored.
    target.write_text(json.dumps({
        "format": "76% of something",
        "auto_fail_check": "pass",
    }))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    }
    rc, _, err = run_hook(payload)
    assert rc == 0, f"non-content fields should not trip the verifier; got {rc}; stderr={err}"


def test_out_of_scope_path_silent(tmp_path: Path) -> None:
    make_instance(tmp_path)
    target = tmp_path / "random.json"
    target.write_text(json.dumps({"linkedin_draft": "76% nope"}))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    }
    rc, _, err = run_hook(payload)
    assert rc == 0, f"out-of-scope path should be silent; got {rc}; stderr={err}"


def test_non_edit_tool_silent(tmp_path: Path) -> None:
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    target.write_text(json.dumps({"x_thread": ["76% bogus"]}))
    payload = {
        "tool_name": "Read",
        "tool_input": {"file_path": str(target)},
    }
    rc, _, err = run_hook(payload)
    assert rc == 0, f"non-Edit/Write tool should be silent; got {rc}; stderr={err}"


def test_cli_clean_file_exits_zero(tmp_path: Path) -> None:
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    target.write_text(json.dumps({"x_thread": ["42 handoffs across 6 teams."]}))
    rc, out, err = run_cli(str(target))
    assert rc == 0, f"CLI clean file should exit 0; got {rc}; out={out}; err={err}"
    assert "clean" in out


def test_cli_dirty_file_exits_two(tmp_path: Path) -> None:
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    target.write_text(json.dumps({"x_thread": ["fake 99% claim"]}))
    rc, out, err = run_cli(str(target))
    assert rc == 2, f"CLI dirty file should exit 2; got {rc}; out={out}; err={err}"


def test_missing_registry_degrades_in_hook_mode(tmp_path: Path) -> None:
    """No registry reachable = the HOOK degrades (exit 0 + a stderr note). It
    does not refuse.

    Scar (ASK-339): this hook is wired in settings-template.json, so it ships
    to every instance. `canonical/` is an INSTANCE_OWNED_SUBTREES entry that
    `kipi update` excludes, and stat-registry-extract.py deliberately does not
    auto-write entries ("auto-extraction can't fully replace curation" -- its
    own docstring), so neither the skeleton nor any script can put a registry
    into an instance. Measured 2026-07-23: 1 of 24 instances had one. Exit 2
    here would have made every in-scope content write in the other 23 a
    refusal: a gate red on its own population, which is how a gate gets
    switched off. The hazard is a claim that CONTRADICTS the registry, and with
    no registry there is nothing to contradict.

    CLI mode still exits 2 on the same condition
    (test_cli_missing_registry_exits_two_not_one): running the verifier by hand
    is a deliberate request to verify, and answering that with silence is the
    lie this script exists to prevent.
    """
    bus = tmp_path / ".q-system" / "agent-pipeline" / "bus" / "2026-05-21"
    bus.mkdir(parents=True)
    target = bus / "tl-content.json"
    target.write_text(json.dumps({"x_thread": ["42 handoffs"]}))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    }
    # Clamp registry lookup to a known-missing path so the walk doesn't
    # find an unrelated repo's registry on dev machines.
    rc, _, err = run_hook(
        payload,
        extra_env={
            "STAT_VERIFY_BOOTSTRAP": "",
            "STAT_REGISTRY_PATH": str(tmp_path / "nope-registry.json"),
        },
    )
    assert rc == 0, f"expected degrade exit 0 on missing registry; got {rc}; stderr={err}"
    assert "registry" in err.lower(), f"expected registry note in stderr; got: {err!r}"
    assert "not verified" in err.lower(), (
        f"the degrade must SAY it did not verify, or silence reads as a pass; got: {err!r}"
    )


def test_bootstrap_variable_no_longer_changes_the_verdict(tmp_path: Path) -> None:
    """STAT_VERIFY_BOOTSTRAP is dead and nothing may claim it is a hatch.

    This replaces test_bootstrap_escape_allows_missing_registry, which could
    not fail (PR #940 review, minor): that test set the variable to "1" and
    asserted exit 0, but hook mode degrades unconditionally now, so it passed
    with the variable unset, "0", or anything else, while decisions.md counted
    it in the pin. The falsifiable claim is that the variable is INERT -- same
    rc, same stderr, set or unset -- and that no message names it.
    """
    bus = tmp_path / ".q-system" / "agent-pipeline" / "bus" / "2026-05-21"
    bus.mkdir(parents=True)
    target = bus / "tl-content.json"
    target.write_text(json.dumps({"x_thread": ["42 handoffs"]}))
    payload = {"tool_name": "Write", "tool_input": {"file_path": str(target)}}
    nope = str(tmp_path / "nope-registry.json")

    on = run_hook(payload, extra_env={"STAT_VERIFY_BOOTSTRAP": "1",
                                      "STAT_REGISTRY_PATH": nope})
    off = run_hook(payload, extra_env={"STAT_VERIFY_BOOTSTRAP": "",
                                       "STAT_REGISTRY_PATH": nope})
    assert on == off, (
        "STAT_VERIFY_BOOTSTRAP still changes the verdict, so either the hatch "
        f"is back or the degrade is conditional. on={on!r} off={off!r}")
    assert on[0] == 0, f"expected the unconditional degrade; got {on[0]}"

    # CLI mode too: it exits 2, and must not tell the reader to set a dead var.
    proc = subprocess.run(
        ["python3", str(SCRIPT), str(target)], capture_output=True, text=True,
        env={**os.environ, "STAT_REGISTRY_PATH": nope},
    )
    assert proc.returncode == 2, proc.returncode
    assert "STAT_VERIFY_BOOTSTRAP" not in proc.stderr, (
        "the CLI still instructs a variable whose implementation is gone: "
        f"{proc.stderr!r}")


# --- a registry that exists but cannot verify (PR #940 review, both majors) ---
# Each of these used to reach the lint with an empty approved set and refuse
# EVERY numeric in every in-scope write, which is strictly worse than the
# missing-registry case that degrades. The malformed one was not even a
# refusal: it was an unhandled JSONDecodeError at exit 1.

UNUSABLE_REGISTRIES = {
    "empty-stub": "{}",
    "empty-stats": '{"version": 1, "stats": []}',
    "stats-not-a-list": '{"version": 1, "stats": {"siem": {}}}',
    "entries-without-numerics": '{"version": 1, "stats": [{"id": "siem"}]}',
    "malformed-json": '{"version": 1, "stats": [',
}


def _unusable_case(tmp_path: Path, name: str) -> tuple[Path, str]:
    bus = tmp_path / ".q-system" / "agent-pipeline" / "bus" / "2026-05-21"
    bus.mkdir(parents=True)
    target = bus / "tl-content.json"
    # A numeric that no registry approves: the refusal this would have been.
    target.write_text(json.dumps({"x_thread": ["76% of ATT&CK coverage"]}))
    registry = tmp_path / "canonical-reg.json"
    registry.write_text(UNUSABLE_REGISTRIES[name])
    return target, str(registry)


def test_unusable_registry_degrades_in_hook_mode(tmp_path: Path) -> None:
    for name in UNUSABLE_REGISTRIES:
        case_dir = tmp_path / name
        case_dir.mkdir()
        target, registry = _unusable_case(case_dir, name)
        payload = {"tool_name": "Write", "tool_input": {"file_path": str(target)}}
        rc, _, err = run_hook(payload, extra_env={"STAT_REGISTRY_PATH": registry})
        assert rc == 0, (
            f"{name}: a registry that cannot verify must degrade like absence, "
            f"not refuse (or traceback); got rc={rc} stderr={err!r}")
        assert "not verified" in err.lower(), (
            f"{name}: the degrade must SAY it did not verify, or silence reads "
            f"as a pass; got {err!r}")
        assert "Traceback" not in err, f"{name}: crashed instead of degrading: {err!r}"


def test_unusable_registry_names_which_fault_in_cli_mode(tmp_path: Path) -> None:
    """Negative control for the test above: a degrade that said nothing, or
    said the same thing for every fault, would pass it. CLI mode is a
    deliberate request to verify, so it exits 2 and the reason distinguishes
    "no approved numerics" from "not valid JSON" -- different curator fixes.
    """
    reasons = {}
    for name in UNUSABLE_REGISTRIES:
        case_dir = tmp_path / name
        case_dir.mkdir()
        target, registry = _unusable_case(case_dir, name)
        proc = subprocess.run(
            ["python3", str(SCRIPT), str(target)], capture_output=True, text=True,
            env={**os.environ, "STAT_REGISTRY_PATH": registry},
        )
        assert proc.returncode == 2, (
            f"{name}: CLI must exit 2 on an unusable registry; got "
            f"{proc.returncode}; stderr={proc.stderr!r}")
        assert "Traceback" not in proc.stderr, f"{name}: {proc.stderr!r}"
        reasons[name] = proc.stderr
    assert "not valid JSON" in reasons["malformed-json"], reasons["malformed-json"]
    assert "no approved numerics" in reasons["entries-without-numerics"], \
        reasons["entries-without-numerics"]
    assert "no `stats` list" in reasons["empty-stub"], reasons["empty-stub"]


def test_a_usable_registry_still_refuses(tmp_path: Path) -> None:
    """The control for the whole degrade family: if the guard above were too
    wide, every registry would read as unusable and the gate would verify
    nothing while reporting success. One real registry, one bad numeric, rc=2.
    """
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    target.write_text(json.dumps({"x_thread": ["76% of ATT&CK coverage"]}))
    rc, _, err = run_hook({"tool_name": "Write",
                           "tool_input": {"file_path": str(target)}})
    assert rc == 2, f"a usable registry must still refuse a bad stat; got {rc} {err!r}"


def test_marketing_assets_are_in_scope(tmp_path: Path) -> None:
    """marketing/assets/ holds published-outward numbers (stats-sheet,
    proof-points, written by /q-market-assets), so it is gated -- while
    marketing/templates/ stays out. PR #940 dropped all of marketing/, which
    over-corrected past the measured false positives (all four were under
    templates/).
    """
    make_instance(tmp_path)
    assets = tmp_path / "marketing" / "assets"
    assets.mkdir(parents=True)
    sheet = assets / "stats-sheet.md"
    sheet.write_text("SIEMs are missing 76% of ATT&CK coverage.\n")
    rc, _, err = run_hook({"tool_name": "Write",
                           "tool_input": {"file_path": str(sheet)}})
    assert rc == 2, (
        f"marketing/assets must be gated; got rc={rc} stderr={err!r}")


def test_concurrent_refusals_all_reach_the_audit_log(tmp_path: Path) -> None:
    """6 parallel refusals in one bus dir recorded 3 before the flock (PR #940
    review, minor): each process read the list before any of them wrote it.
    """
    make_instance(tmp_path)
    # append_block_log writes into bus/<TODAY>/ and returns early if that dir
    # does not exist, so the fixture has to be today's, not the 2026-05-21 one
    # the other cases use.
    bus = (tmp_path / ".q-system" / "agent-pipeline" / "bus"
           / _dt.date.today().isoformat())
    bus.mkdir(parents=True)
    targets = []
    for i in range(6):
        t = bus / f"tl-content-post-{i}.json"
        t.write_text(json.dumps({"x_thread": [f"{70 + i}% of ATT&CK coverage"]}))
        targets.append(t)
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    procs = [
        subprocess.Popen(
            ["python3", str(SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env=env,
        )
        for _ in targets
    ]
    for proc, target in zip(procs, targets):
        proc.stdin.write(json.dumps(
            {"tool_name": "Write", "tool_input": {"file_path": str(target)}}))
        proc.stdin.close()
    rcs = [p.wait(timeout=60) for p in procs]
    assert rcs == [2] * 6, f"expected 6 refusals, got {rcs}"
    log = bus / "stat-verify-blocks.json"
    entries = json.loads(log.read_text())
    logged = {e["file_path"] for e in entries}
    assert logged == {str(t) for t in targets}, (
        f"audit entries lost under concurrency: {len(logged)} of 6 recorded; "
        f"missing {sorted({str(t) for t in targets} - logged)}")


def test_cli_missing_registry_exits_two_not_one(tmp_path: Path) -> None:
    """CLI mode aligns with hook mode: exit 2 on missing registry, not 1."""
    target = tmp_path / "lone.json"
    target.write_text(json.dumps({"x_thread": ["42 handoffs"]}))
    proc = subprocess.run(
        ["python3", str(SCRIPT), str(target)],
        capture_output=True,
        text=True,
        env={**os.environ, "STAT_REGISTRY_PATH": str(tmp_path / "nope-registry.json")},
    )
    assert proc.returncode == 2, (
        f"CLI must exit 2 on missing registry; got {proc.returncode}; "
        f"stderr={proc.stderr!r}"
    )


def test_find_registry_does_not_walk_into_sibling_subtree(tmp_path: Path) -> None:
    """find_registry's parent walk must not satisfy lookup from a sibling
    subtree containing a stat-registry.json. Direct-check semantics only.
    """
    inst_a = tmp_path / "instance-A" / ".q-system" / "agent-pipeline" / "bus" / "2026-05-21"
    inst_a.mkdir(parents=True)
    target = inst_a / "tl-content.json"
    target.write_text(json.dumps({"x_thread": ["42 handoffs"]}))

    inst_b = tmp_path / "instance-B" / "canonical"
    inst_b.mkdir(parents=True)
    (inst_b / "stat-registry.json").write_text(json.dumps({"version": 1, "stats": []}))

    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    }
    proc = subprocess.run(
        ["python3", str(SCRIPT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env={k: v for k, v in os.environ.items() if k != "STAT_REGISTRY_PATH"},
    )
    # The sibling registry must not be used. Since ASK-339 an unsatisfied
    # lookup DEGRADES rather than refusing, so the proof moved from the exit
    # code to the stderr note: "no canonical/stat-registry.json found" is the
    # verifier saying it never resolved instance-B's registry. A bare exit 0
    # would not prove that, which is why the note is asserted and not just rc.
    assert proc.returncode == 0, (
        f"degrade expected on an unsatisfied walk; got {proc.returncode}; "
        f"stderr={proc.stderr!r}"
    )
    assert "no canonical/stat-registry.json found" in proc.stderr, (
        f"walk must not satisfy from sibling subtree; got: {proc.stderr!r}"
    )


def test_phrasing_does_not_launder_unapproved_numeric(tmp_path: Path) -> None:
    """A canonical phrasing in context must contain the token to validate it.
    'SIEMs cover 21% of ATT&CK ... missing 76%' must block 76%."""
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    target.write_text(json.dumps({
        "x_thread": [
            "SIEMs cover 21% of ATT&CK and are missing 76% of ATT&CK.",
        ],
    }))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    }
    rc, _, err = run_hook(payload)
    assert rc == 2, f"context laundering must not pass 76%; got {rc}; err={err!r}"
    assert "76%" in err, f"expected 76% in error; got {err!r}"


def test_unreadable_file_fails_closed(tmp_path: Path) -> None:
    """A file the linter cannot read must fail closed, not be silently
    treated as clean."""
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    target.write_bytes(b"\xff\xfe\x00\x00\xff")
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    }
    rc, _, err = run_hook(payload)
    assert rc == 2, f"unreadable file must fail closed; got {rc}; err={err!r}"
    assert "unreadable" in err.lower() or "cannot read" in err.lower()


def test_malformed_json_fails_closed(tmp_path: Path) -> None:
    """Malformed in-scope JSON must fail closed, not silently pass."""
    bus = make_instance(tmp_path)
    target = bus / "tl-content.json"
    target.write_text("{ this is not json")
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    }
    rc, _, err = run_hook(payload)
    assert rc == 2, f"malformed JSON must fail closed; got {rc}; err={err!r}"
    assert "malformed" in err.lower() or "json" in err.lower()


def test_dollar_range_extracted_as_one_token(tmp_path: Path) -> None:
    """`$25-75K` must extract as a single token so the upper bound is
    verified, not silently dropped."""
    bus = make_instance(tmp_path, stat_overrides=[
        {
            "id": "demo-acv",
            "approved_numerics": ["$25-75K"],
            "canonical_phrasings": ["$25-75K pilot"],
        },
    ])
    target = bus / "tl-content.json"
    target.write_text(json.dumps({"linkedin_draft": "Pilot ACV is $25-75K."}))
    payload = {"tool_name": "Write", "tool_input": {"file_path": str(target)}}
    rc, _, err = run_hook(payload)
    assert rc == 0, f"$25-75K should pass with approved range; got {rc}; err={err!r}"

    target.write_text(json.dumps({"linkedin_draft": "Pilot ACV is $25-99K."}))
    rc, _, err = run_hook(payload)
    assert rc == 2, f"$25-99K must block (upper bound not approved); got {rc}; err={err!r}"


def test_marketing_templates_are_out_of_scope(tmp_path: Path) -> None:
    """A file under marketing/ is authoring instruction, not published content,
    and must not be gated.

    Scar (ASK-339): measured against this repo's own 27 in-scope markdown
    files, `marketing/.*\\.md$` produced 4 of the 6 refusals and every one was
    a false positive -- "7-10 days" (a follow-up cadence in
    marketing/templates/cold-outreach.md), "2-3x" (a posting cadence),
    "2 weeks" (a PRD observation window), "7+ days" (a loop age in a schema
    doc). None is a stat claim. The 2026-05-21 scar was a PUBLISHED tweet, and
    the output/ patterns already cover every published surface.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("sv", str(SCRIPT))
    sv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sv)

    for path in (
        "q-system/marketing/templates/cold-outreach.md",
        "q-system/marketing/templates/prd.md",
        "q-system/marketing/content-guardrails.md",
    ):
        assert not sv.is_in_scope(path), f"{path} must be out of scope"

    # The published surfaces the scar was actually about stay in scope.
    for path in (
        "q-system/output/articles/21-byte-file.md",
        "q-system/output/linkedin-post-2026-05-21.md",
        "q-system/output/medium-ai-agents.md",
        "q-system/output/x-draft-2026-05-21.md",
    ):
        assert sv.is_in_scope(path), f"{path} must stay in scope"


def test_ingested_inbound_dm_is_not_refused(tmp_path: Path) -> None:
    """A prospect's own numbers, in their own inbound DM, are not ours to verify.

    sp-21328c95. `linkedin-dms.json` is not in BUS_METADATA_BASENAMES, and every
    content field it declares is INBOUND: `last_message_text` and
    `thread_summary` are what the prospect wrote, `connection_request_context`
    is the note they sent. Those key names match "message", "text" and
    "thread" in CONTENT_KEY_SUBSTRINGS, so the hook refused the pipeline's own
    ingestion write over a stat the prospect claimed -- the exact case the
    denylist's own comment says must not be gated.
    """
    bus = make_instance(tmp_path)
    target = bus / "linkedin-dms.json"
    target.write_text(json.dumps({
        "dms": [{
            "contact_name": "A Prospect",
            "last_message_text": "we cut alert triage 76% last quarter",
            "thread_summary": "claims a 76% reduction",
        }],
        "connection_accepts": [{
            "contact_name": "A Prospect",
            "connection_request_context": "saw your 999% post",
        }],
    }))
    rc, _, err = run_hook({
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    })
    assert rc == 0, f"ingested inbound DM must not be refused; rc={rc} stderr={err}"


def test_ingested_prospect_post_is_not_refused(tmp_path: Path) -> None:
    """The prospect's own post text, ingested verbatim, is not ours to verify.

    sp-21328c95, the mixed-file half. `hitlist.json` carries BOTH kinds in one
    file: `actions[].post_full_text` is the prospect's post, scraped, while
    `actions[].copy` is the founder's drafted reply. A file-level denylist
    cannot express that, which is why the fix is key-level.
    """
    bus = make_instance(tmp_path)
    target = bus / "hitlist.json"
    target.write_text(json.dumps({
        "actions": [{
            "contact_name": "A Prospect",
            "post_full_text": "our SOC cut noise 76% with one rule change",
            "copy": "Worth comparing against the 21% coverage figure.",
        }],
    }))
    rc, _, err = run_hook({
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    })
    assert rc == 0, f"ingested prospect post must not be refused; rc={rc} stderr={err}"


def test_founder_draft_in_a_mixed_bus_file_still_refuses(tmp_path: Path) -> None:
    """The control a too-wide fix breaks.

    Denylisting `hitlist.json` wholesale would silence the gate on
    `actions[].copy`, the founder's outbound comment -- published content, the
    2026-05-21 defect class exactly. This test fails if the ingestion exclusion
    is widened from keys to files.
    """
    bus = make_instance(tmp_path)
    target = bus / "hitlist.json"
    target.write_text(json.dumps({
        "actions": [{
            "post_full_text": "their own post, no numbers here",
            "copy": "SIEMs are missing 76% of ATT&CK coverage.",
        }],
    }))
    rc, _, err = run_hook({
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    })
    assert rc == 2, f"founder draft in a mixed file must still refuse; rc={rc}"
    assert "76%" in err, f"expected '76%' in stderr; got {err!r}"


def test_founder_drafts_in_signals_still_refuse(tmp_path: Path) -> None:
    """signals.json is mixed too, and its drafts are the published surfaces.

    `signals_found[]` is ingested third-party article content, while
    `linkedin_draft`, `x_draft` and `reddit_draft.comment` are what goes out
    under the founder's name. The 2026-05-21 scar was a tweet. A file-level
    denylist here would remove the gate from the scar's own surface.
    """
    bus = make_instance(tmp_path)
    target = bus / "signals.json"
    target.write_text(json.dumps({
        "signals_found": [{"title": "A vendor report", "summary": "claims 76%"}],
        "linkedin_draft": "SIEMs are missing 76% of ATT&CK coverage.",
    }))
    rc, _, err = run_hook({
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    })
    assert rc == 2, f"signals.json founder draft must still refuse; rc={rc}"
    assert "76%" in err, f"expected '76%' in stderr; got {err!r}"


def test_both_key_classes_in_one_nested_record(tmp_path: Path) -> None:
    """One real file, both directions, nested two levels deep.

    sp-21328c95. `connection-mining.json` carries the prospect's own
    `matches[].headline` next to the founder's `matches[].draft_dm` in the same
    record. The draft must still refuse (it goes out under his name) and the
    headline must not (it is theirs). Nesting under the non-content container
    `matches` is deliberate: it pins that the keyed descent still reaches a
    founder draft, which a too-aggressive prune would silently stop finding.
    """
    bus = make_instance(tmp_path)
    target = bus / "connection-mining.json"

    # The prospect's own headline alone: nothing for us to verify.
    target.write_text(json.dumps({
        "matches": [{
            "name": "A Prospect",
            "headline": "cut SOC noise 76% | security leader",
            "draft_dm": "Saw your work. Worth a conversation?",
        }],
    }))
    rc, _, err = run_hook({
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    })
    assert rc == 0, f"prospect headline must not be refused; rc={rc} stderr={err}"

    # The founder's drafted DM, same key depth: still gated.
    target.write_text(json.dumps({
        "matches": [{
            "name": "A Prospect",
            "headline": "security leader",
            "draft_dm": "SIEMs are missing 76% of ATT&CK coverage.",
        }],
    }))
    rc, _, err = run_hook({
        "tool_name": "Write",
        "tool_input": {"file_path": str(target)},
    })
    assert rc == 2, f"nested founder draft must still refuse; rc={rc}"
    assert "76%" in err, f"expected '76%' in stderr; got {err!r}"


def test_self_test_passes(tmp_path: Path) -> None:
    proc = subprocess.run(
        ["python3", str(SCRIPT), "--self-test"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"self-test failed: {proc.stdout}\n{proc.stderr}"


TESTS = [
    test_in_scope_bus_content_with_bad_stat_blocks,
    test_missing_registry_degrades_in_hook_mode,
    test_marketing_templates_are_out_of_scope,
    test_marketing_assets_are_in_scope,
    test_bootstrap_variable_no_longer_changes_the_verdict,
    test_unusable_registry_degrades_in_hook_mode,
    test_unusable_registry_names_which_fault_in_cli_mode,
    test_a_usable_registry_still_refuses,
    test_concurrent_refusals_all_reach_the_audit_log,
    test_in_scope_bus_content_with_canonical_stat_passes,
    test_unvalidated_tag_allows_unknown_stat,
    test_skip_marker_bypasses_entire_file,
    test_metadata_bus_file_out_of_scope,
    test_non_content_fields_ignored,
    test_out_of_scope_path_silent,
    test_non_edit_tool_silent,
    test_cli_clean_file_exits_zero,
    test_cli_dirty_file_exits_two,
    test_cli_missing_registry_exits_two_not_one,
    test_find_registry_does_not_walk_into_sibling_subtree,
    test_phrasing_does_not_launder_unapproved_numeric,
    test_unreadable_file_fails_closed,
    test_malformed_json_fails_closed,
    test_dollar_range_extracted_as_one_token,
    test_ingested_inbound_dm_is_not_refused,
    test_ingested_prospect_post_is_not_refused,
    test_founder_draft_in_a_mixed_bus_file_still_refuses,
    test_founder_drafts_in_signals_still_refuse,
    test_both_key_classes_in_one_nested_record,
    test_self_test_passes,
]


def main() -> int:
    failures: list[tuple[str, str]] = []
    for fn in TESTS:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            try:
                fn(tmp)
                print(f"  [PASS] {fn.__name__}")
            except AssertionError as e:
                print(f"  [FAIL] {fn.__name__}: {e}")
                failures.append((fn.__name__, str(e)))
            except Exception as e:
                print(f"  [ERROR] {fn.__name__}: {type(e).__name__}: {e}")
                failures.append((fn.__name__, f"{type(e).__name__}: {e}"))
    print()
    if failures:
        print(f"{len(failures)} of {len(TESTS)} FAILED", file=sys.stderr)
        return 1
    print(f"all {len(TESTS)} tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""ASK-7149 batch: executable checks for three founder rulings.

Holds the acts, not the lesson words:
  * feedback_continuation_trigger.md (continuation-trigger-discipline): a Stop
    hook refuses a continuation-only ending when no background trigger is pending;
  * feedback_jev_no_privacy_block.md (feedback-jev-no-privacy-block):
    consulting/client tickets are admitted to Jev scoring and ranking;
  * project_knowledge_supply_reader.md (project-knowledge-supply-reader): the
    reader refuses the skeleton root and opens no skeleton manifest.

Run: python3 test_ask_7149_code_enforcers.py [--mutants]
"""
from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ("knowledge_supply.py", "background-job-stop-gate.py",
         "jev_backlog_rank.py", "test_ask_7149_code_enforcers.py")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def code_path(root: Path, name: str) -> Path:
    local = root / name
    if local.is_file():
        return local
    return root.parents[2] / "plugins" / "kipi-core" / "hooks" / name


def check_continuation_gate(root: Path) -> None:
    hook = code_path(root, "background-job-stop-gate.py")
    with tempfile.TemporaryDirectory(prefix="ask7149-stop-") as d:
        tmp = Path(d)
        transcript = tmp / "transcript.jsonl"
        rows = [
            {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "text", "text": ""}]}},
        ]
        payload = {"hook_event_name": "Stop", "transcript_path": str(transcript)}

        def run_rows(records, stop_hook_active=False):
            transcript.write_text("".join(json.dumps(r) + "\n" for r in records))
            body = dict(payload, stop_hook_active=stop_hook_active)
            return subprocess.run([sys.executable, str(hook)], input=json.dumps(body),
                                  capture_output=True, text=True, timeout=20)

        def run_hook(text, stop_hook_active=False):
            rows[0]["message"]["content"][0]["text"] = text
            return run_rows(rows, stop_hook_active)

        p = run_hook("The edit is done. Next I'll run the check.")
        assert p.returncode == 2, (p.returncode, p.stderr)
        assert "CONTINUATION GATE" in p.stderr, p.stderr

        p = run_hook("Done. Which ticket should I take next?")
        assert p.returncode == 0, (p.returncode, p.stderr)

        p = run_hook("Continuing with the next batch.")
        assert p.returncode == 2, (p.returncode, p.stderr)

        p = run_hook("Continuing work on the next batch.")
        assert p.returncode == 2, (p.returncode, p.stderr)

        p = run_hook("I'm continuing the refactor.")
        assert p.returncode == 2, (p.returncode, p.stderr)

        for text in (
            "Done. No continuing work is needed.",
            "The continuing education note is filed.",
            "Continuing the refactor is unnecessary; the requested fix is complete.",
            "Continuing the refactor would be premature.",
            "Continuing the migration is not required.",
            "Continuing with the migration is no longer planned; the requested fix is complete.",
            "The migration is starting now.",
            "Starting the migration now would be premature.",
            "I will continue to be available if you want changes. The requested edit is complete.",
            "We will be continuing to support the released version. No further work is planned.",
        ):
            p = run_hook(text)
            assert p.returncode == 0, (text, p.returncode, p.stderr)

        announcement = {
            "type": "assistant",
            "message": {"role": "assistant", "content": [
                {"type": "text", "text": "Next I'll run the check."},
                {"type": "tool_use", "id": "toolu_check", "name": "Bash",
                 "input": {"command": "true"}},
            ]},
        }
        tool_result = {
            "type": "user",
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_check", "content": "ok"},
            ]},
        }
        p = run_rows([announcement, tool_result])
        assert p.returncode == 0, (p.returncode, p.stderr)

        p = run_hook("The edit is done. Next I'll run the check.", stop_hook_active=True)
        assert p.returncode == 0, (p.returncode, p.stderr)


def check_jev_admits_client_tickets(root: Path) -> None:
    jbr = load("jbr_ask7149", root / "jev_backlog_rank.py")
    jbr._ROOTS = ("acme foundry",)
    now = dt.datetime(2026, 12, 24, tzinfo=dt.timezone.utc)
    old = (now - dt.timedelta(days=10)).isoformat().replace("+00:00", "Z")
    client = {"identifier": "ASK-C1", "title": "Acme Foundry migration",
              "description": "consulting ticket", "createdAt": old, "canceledAt": old,
              "state": {"name": "Canceled", "type": "canceled"},
              "project": {"name": "Acme Foundry"}}
    gold = {c.ident: c for c in jbr.build_gold([client], [], now=now)}
    assert "ASK-C1" in gold, "client ticket was refused from Jev scoring"

    before = dt.datetime(2026, 9, 28, tzinfo=dt.timezone.utc)
    old_gold = {c.ident: c for c in jbr.build_gold([client], [], now=before)}
    assert "ASK-C1" not in old_gold, "pre-ruling historical scores keep the old refusal"

    with tempfile.TemporaryDirectory(prefix="ask7149-jev-rank-") as d:
        run_dir = Path(d)
        jbr.RUN_DIR = run_dir
        jbr.GATE_FILE = run_dir / "gate.json"
        jbr.GATE_FILE.write_text('{"passed": true}')
        opened = dict(client, state={"name": "Backlog", "type": "backlog"}, canceledAt=None)
        jbr.fetch_issues = lambda cache, refresh: [opened]
        seen = []

        def fake_scores(cases, path):
            seen.extend(c.ident for c in cases)
            return {"ASK-C1": 0.9}, [], {"tokens_for_cases": 0}

        jbr.jev_scores = fake_scores
        args = type("Args", (), {"refresh": False})()
        with contextlib.redirect_stdout(io.StringIO()):
            assert jbr.cmd_rank(args) == 0
        assert seen == ["ASK-C1"], "client ticket was refused from Jev ranking"

        def no_roots():
            raise SystemExit("ROOTS_REQUIRED")

        jbr.client_roots = no_roots
        jbr.fetch_issues = lambda cache, refresh: [opened]
        args = type("Args", (), {"refresh": False, "observations": None})()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                jbr.cmd_score(args)
        except SystemExit as exc:
            assert "answer key has one class only" in str(exc), exc
        else:
            raise AssertionError("score did not reach its answer-key guard")


def check_knowledge_refuses_skeleton(root: Path) -> None:
    ks = load("ks_ask7149", root / "knowledge_supply.py")
    with tempfile.TemporaryDirectory(prefix="ask7149-ks-") as d:
        skeleton = Path(d) / "kipi-system"
        scripts = skeleton / "q-system" / ".q-system" / "scripts"
        scripts.mkdir(parents=True)
        (skeleton / "q-system" / "memory").mkdir()
        (skeleton / "instance-registry.json").write_text("{}")
        (scripts / "knowledge_supply.py").write_text("# skeleton copy\n")
        called = []
        real = ks.load_manifest
        ks.load_manifest = lambda *a, **k: called.append(a) or real(*a, **k)
        try:
            assert ks.supply(skeleton, "what do we know", session_id="t", record=False) is None
        finally:
            ks.load_manifest = real
        assert not called, "the skeleton manifest was opened"


CASES = (check_continuation_gate, check_jev_admits_client_tickets,
         check_knowledge_refuses_skeleton)

MUTANTS = (
    ("continuation gate absent",
     'if not running and not payload.get("stop_hook_active") and continuation_without_trigger(last_assistant_text(transcript)):',
     'if False:', "background-job-stop-gate.py"),
    ("continuation phrase ignored",
     'return bool(_CONTINUATION_RE.search(_final_statement(tail)))', 'return False',
     "background-job-stop-gate.py"),
    ("client tickets still refused by scoring",
     'if not admit_client and is_client(i):',
     'if is_client(i):', "jev_backlog_rank.py"),
    ("pre-ruling scores lose the old refusal",
     'admit_client = now.date() >= dt.date(2026, 12, 8)',
     'admit_client = True', "jev_backlog_rank.py"),
    ("client tickets still refused by ranking",
     'for i in issues:\n        if (i.get("state") or {}).get("type") not in open_types:',
     'for i in issues:\n        if is_client(i) or (i.get("state") or {}).get("type") not in open_types:',
     "jev_backlog_rank.py"),
    ("score counts require the retired roots file",
     '    decisions = load_decisions(args.observations)\n    cases = build_gold(issues, decisions)',
     '    decisions = load_decisions(args.observations)\n    n_client = sum(1 for i in issues if is_client(i))\n    cases = build_gold(issues, decisions)',
     "jev_backlog_rank.py"),
    ("skeleton root not refused",
     'if is_kipi_skeleton(root):\n        return None',
     'if False:\n        return None', "knowledge_supply.py"),
)


def run_cases(root: Path) -> list[str]:
    failed = []
    for fn in CASES:
        try:
            fn(root)
            print(f"PASS {fn.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed.append(fn.__name__)
            print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    return failed


def run_mutants() -> list[str]:
    failed = []
    for name, old, new, filename in MUTANTS:
        d = Path(tempfile.mkdtemp(prefix="ask7149-mutant-"))
        for f in FILES:
            shutil.copy(code_path(HERE, f), d / f)
        p = d / filename
        src = p.read_text()
        if old not in src:
            failed.append(name)
            print(f"FAIL mutant target present: {name}")
            continue
        p.write_text(src.replace(old, new, 1))
        r = subprocess.run([sys.executable, str(d / FILES[-1])],
                           capture_output=True, text=True, timeout=90)
        if r.returncode == 0:
            failed.append(name)
            print(f"FAIL mutant survived: {name}")
        else:
            print(f"PASS mutant killed: {name}")
    return failed


if __name__ == "__main__":
    bad = run_cases(HERE)
    if "--mutants" in sys.argv:
        bad += run_mutants()
    print(f"{len(bad)} failed")
    sys.exit(1 if bad else 0)
#!/usr/bin/env python3
"""ASK-7149c: executable checks for two founder rulings.

Holds the acts, not the lesson words:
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
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ("knowledge_supply.py", "jev_backlog_rank.py",
         "test_ask_7149_code_enforcers.py")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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
        observations = run_dir / "observations.jsonl"
        observations.write_text("")
        args = type("Args", (), {"refresh": False, "observations": str(observations)})()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                jbr.cmd_score(args)
        except SystemExit as exc:
            assert "answer key has one class only" in str(exc), exc
        else:
            raise AssertionError("score did not reach its answer-key guard")


def make_skeleton(base: Path) -> Path:
    skeleton = base / "kipi-system"
    scripts = skeleton / "q-system" / ".q-system" / "scripts"
    scripts.mkdir(parents=True)
    (skeleton / "q-system" / "memory").mkdir()
    (skeleton / "instance-registry.json").write_text("{}")
    (scripts / "knowledge_supply.py").write_text("# skeleton copy\n")
    return skeleton


def check_knowledge_refuses_skeleton(root: Path) -> None:
    ks = load("ks_ask7149", root / "knowledge_supply.py")
    with tempfile.TemporaryDirectory(prefix="ask7149-ks-") as d:
        skeleton = make_skeleton(Path(d))
        called = []
        real = ks.load_manifest
        ks.load_manifest = lambda *a, **k: called.append(a) or real(*a, **k)
        try:
            assert ks.supply(skeleton, "what do we know", session_id="t", record=False) is None
        finally:
            ks.load_manifest = real
        assert not called, "the skeleton manifest was opened"


def check_knowledge_manual_refuses_skeleton(root: Path) -> None:
    ks = load("ks_ask7149_manual", root / "knowledge_supply.py")
    with tempfile.TemporaryDirectory(prefix="ask7149-ks-manual-") as d:
        skeleton = make_skeleton(Path(d))
        opened = []
        real = (ks.load_manifest, ks.load_all_stores, ks.build_index, ks.resolve_entities)

        def fake_manifest(*a, **k):
            opened.append("manifest")
            return {}, Path("unused")

        def fake_stores(*a, **k):
            opened.append("stores")
            return {"doc_files": []}, [], {}

        ks.load_manifest = fake_manifest
        ks.load_all_stores = fake_stores
        ks.build_index = lambda *a, **k: {}
        ks.resolve_entities = lambda *a, **k: []
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = ks.manual_probe(skeleton, "what do we know")
        finally:
            ks.load_manifest, ks.load_all_stores, ks.build_index, ks.resolve_entities = real
        assert rc == 0, rc
        assert not opened, f"manual skeleton diagnostics opened: {opened}"
        assert "reason=skeleton_root" in out.getvalue(), out.getvalue()


CASES = (check_jev_admits_client_tickets,
         check_knowledge_refuses_skeleton,
         check_knowledge_manual_refuses_skeleton)

MUTANTS = (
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
            shutil.copy(HERE / f, d / f)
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

"""Keep test runs on stand-ins instead of the real AWS account."""
from __future__ import annotations

import importlib.util
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
TABLE = SCRIPTS.parent / "model-routing.json"
SANITISED = ("PYTEST_CURRENT_TEST", "KIPI_AWS_BIN", "KIPI_OPENCODE_BIN", "KIPI_BEDROCK_PROBE")


@pytest.fixture
def isolated(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "calls"
    for name in ("aws", "opencode"):
        standin = bindir / name
        standin.write_text(
            "#!/bin/sh\n"
            "{\n"
            f"  printf 'program={name} argv=%s\\n' \"$*\"\n"
            "  printf 'AWS_PROFILE=%s\\nAWS_REGION=%s\\n' \"${AWS_PROFILE-}\" \"${AWS_REGION-}\"\n"
            f"}} >> {shlex.quote(str(log))}\n"
            "exit 1\n"
        )
        standin.chmod(0o755)
    (tmp_path / "home").mkdir()
    (tmp_path / "scratch").mkdir()
    env = dict(os.environ)
    for key in SANITISED:
        env.pop(key, None)
    env.update(HOME=str(tmp_path / "home"), TMPDIR=str(tmp_path / "scratch"),
               KIPI_STATE_DIR=str(tmp_path / "state"),
               PATH=str(bindir) + os.pathsep + env.get("PATH", ""))
    return env, log


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_suite(tmp_path, env, command):
    suite = tmp_path / "test-some-suite.sh"
    suite.write_text(command + "\n")
    return subprocess.run(["bash", str(suite)], env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=30)


def test_bedrock_probe_uses_the_dead_test_account(isolated, tmp_path):
    """A shell suite's AWS stand-in receives only the dead test profile and region."""
    env, log = isolated
    script = shlex.quote(str(SCRIPTS / "bedrock_review.py"))
    run_suite(tmp_path, env, f"python3 {script} probe --model us.moonshotai.kimi-k3.1")
    recorded = log.read_text()
    assert "program=aws " in recorded
    assert "--profile kipi-test-run --region kipi-test-run" in recorded
    assert json.loads(TABLE.read_text())["routes"]["bedrock"]["profile"] not in recorded


def test_fleet_build_exports_the_dead_test_account(isolated, tmp_path):
    """A shell suite's OpenCode stand-in inherits only the dead test account."""
    env, log = isolated
    env["KIPI_BEDROCK_PROBE"] = "true"
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env, capture_output=True)
    script = shlex.quote(str(SCRIPTS / "fleet-run.sh"))
    directory = shlex.quote(str(repo))
    run_suite(tmp_path, env,
              f"bash {script} build --model bedrock:us.amazon.ergo-1.0 --dir {directory} -- \"x\"")
    recorded = log.read_text()
    assert "program=opencode " in recorded
    assert "AWS_PROFILE=kipi-test-run\nAWS_REGION=kipi-test-run" in recorded


def test_non_test_call_still_reads_the_real_row(monkeypatch, capsys):
    """The bedrock verb preserves the real row outside tests and the dead row inside them."""
    module = load_module(SCRIPTS / "model_route.py", "model_route_outside_test")
    monkeypatch.setattr(module, "_in_a_test_run", lambda: False)
    assert module.main(["bedrock"]) == 0
    row = json.loads(TABLE.read_text())["routes"]["bedrock"]
    assert capsys.readouterr().out.split() == [row["profile"], row["region"]]
    monkeypatch.setattr(module, "_in_a_test_run", lambda: True)
    assert module.main(["bedrock"]) == 0
    assert capsys.readouterr().out.split() == [module.TEST_ACCOUNT, module.TEST_ACCOUNT]


def test_lone_model_route_copy_fails_to_the_test_account(tmp_path, monkeypatch):
    """The detector fails closed for lone copies and follows pytest and ancestor markers."""
    root = tmp_path / "q-system" / ".q-system"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(SCRIPTS / "model_route.py", scripts / "model_route.py")
    shutil.copy(TABLE, root / "model-routing.json")
    module = load_module(scripts / "model_route.py", "model_route_lone_copy")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert module._in_a_test_run() is True
    detector = SimpleNamespace(_ancestor_runs_a_test=lambda: None)
    monkeypatch.setattr(module, "_load_script", lambda *_: detector)
    assert module._in_a_test_run() is False
    detector._ancestor_runs_a_test = lambda: (1, "bash test-some-suite.sh")
    assert module._in_a_test_run() is True
    detector._ancestor_runs_a_test = lambda: None
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_lone_copy")
    assert module._in_a_test_run() is True


def test_only_the_two_known_aws_doors_exist():
    """A third direct Bedrock launch site fails this inventory."""
    sources = sorted(p for p in SCRIPTS.iterdir()
                     if p.suffix in (".py", ".sh") and not p.name.startswith("test"))
    owners = lambda token: [p.name for p in sources if token in p.read_text(errors="replace")]
    assert owners('"bedrock-runtime", "converse"') == ["bedrock_review.py"]
    assert owners("amazon-bedrock/$") == ["fleet-run.sh"]

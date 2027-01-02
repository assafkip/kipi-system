"""Keep test runs on stand-ins instead of the real AWS account."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
TABLE = SCRIPTS.parent / "model-routing.json"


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
    env = {
        "PATH": str(bindir) + os.pathsep + os.environ["PATH"],
        "HOME": str(tmp_path / "home"),
        "TMPDIR": str(tmp_path / "scratch"),
        "KIPI_STATE_DIR": str(tmp_path / "state"),
    }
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


def test_fixture_holds_no_inherited_variable(request, monkeypatch):
    """pytest prints a failing test's arguments, so the fixture must not hold a credential."""
    monkeypatch.setenv("MADE_UP_FIXTURE_SECRET", "made-up-secret-value")
    assert "made-up-secret-value" not in repr(request.getfixturevalue("isolated"))


def break_ps(env, tmp_path, failures):
    """The first `failures` calls of ps print nothing and exit 1, the later ones are real."""
    ps = tmp_path / "bin" / "ps"
    count = shlex.quote(str(tmp_path / "ps-calls"))
    ps.write_text(f"#!/bin/sh\necho x >> {count}\n"
                  f"[ $(wc -l < {count}) -gt {failures} ] && exec /bin/ps \"$@\"\nexit 1\n")
    ps.chmod(0o755)


def test_a_suite_gets_the_dead_account_when_ps_never_answers(isolated, tmp_path):
    """Unknown is not no: without ps a test still gets no real account, and is told."""
    env, _ = isolated
    break_ps(env, tmp_path, 10_000)
    result = run_suite(tmp_path, env, f"python3 {shlex.quote(str(SCRIPTS / 'model_route.py'))} bedrock")
    assert result.stdout.split() == ["kipi-test-run", "kipi-test-run"], result.stderr
    assert "cannot tell whether a test runs above" in result.stderr


@pytest.mark.parametrize("call", [
    "python3 {s}/bedrock_review.py probe --model us.moonshotai.kimi-k3.1",
    "KIPI_BEDROCK_PROBE=true bash {s}/fleet-run.sh build --model bedrock:us.amazon.ergo-1.0 --dir . -- x"])
def test_both_readers_say_why_the_account_is_dead(isolated, tmp_path, call):
    """A real build on a machine without ps fails; its log has to name the cause."""
    env, _ = isolated
    break_ps(env, tmp_path, 10_000)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=env, capture_output=True)
    result = run_suite(tmp_path, env, f"cd {shlex.quote(str(tmp_path))}; " + call.format(s=shlex.quote(str(SCRIPTS))))
    assert "cannot tell whether a test runs above" in result.stderr


def test_a_worker_keeps_the_real_account_when_ps_fails_once(isolated, tmp_path):
    """A real build has no test above it, and one failed ps does not take its account."""
    if subprocess.run(["sh", "-c", "/bin/ps -p 1"], capture_output=True).returncode:
        pytest.skip("this sandbox lets nobody run ps, so no worker can be told from a test")
    env, _ = isolated
    break_ps(env, tmp_path, 1)
    worker, out = tmp_path / "worker-run.sh", tmp_path / "OUT"
    # The starting shells end during the sleep, so nothing of pytest is above the worker.
    worker.write_text(f"sleep 1\npython3 {shlex.quote(str(SCRIPTS / 'model_route.py'))} bedrock\necho done\n")
    subprocess.run(["bash", "-c", f"(bash {shlex.quote(str(worker))} > {shlex.quote(str(out))} 2>&1 &)"],
                   env=env, stdin=subprocess.DEVNULL, check=True, timeout=10)
    deadline = time.monotonic() + 30
    while "done" not in (out.read_text() if out.exists() else ""):
        assert time.monotonic() < deadline, "the worker did not end"
        time.sleep(0.1)
    row = json.loads(TABLE.read_text())["routes"]["bedrock"]
    assert out.read_text().split() == [row["profile"], row["region"], "done"]


def test_an_unreadable_chain_is_unknown_and_an_alert_still_goes_out(monkeypatch):
    """The alert guard reads the same walk and keeps its own rule: unknown files the alert."""
    writer = load_module(SCRIPTS / "alert-to-linear.py", "alert_unknown_processes")
    monkeypatch.setattr(writer.time, "sleep", lambda s: None)
    monkeypatch.setattr(writer, "_proc_by_ps", lambda pid: None)
    assert writer._test_above() == ("unknown", None) and writer._ancestor_runs_a_test() is None
    monkeypatch.setattr(writer, "_proc_by_ps", lambda pid: (pid + 1, "worker-run.sh"))
    assert writer._test_above() == ("unknown", None)   # a chain without an end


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
    detector = SimpleNamespace(_test_above=lambda: ("no", None))
    monkeypatch.setattr(module, "_load_script", lambda *_: detector)
    assert module._in_a_test_run() is False
    detector._test_above = lambda: ("test", (1, "bash test-some-suite.sh"))
    assert module._in_a_test_run() is True
    detector._test_above = lambda: ("no", None)
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_lone_copy")
    assert module._in_a_test_run() is True


def bedrock_doors(root):
    """Program files that name a Bedrock call or client, in every folder and in any spelling."""
    names = subprocess.run(["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "--",
                            "*.py", "*.sh", "*.js", "*.mjs", "*.ts", "*.yml", "*.yaml"],
                           capture_output=True, text=True, check=True, timeout=60).stdout.splitlines()
    call = re.compile(r"bedrock-runtime|amazon-bedrock/|AnthropicBedrock|boto3")
    return sorted(n for n in names if not re.search(r"(^|/)(tests?|fixtures)/|(^|/)_?test[-_]", n)
                  and (root / n).is_file() and call.search((root / n).read_text(errors="replace")))


def test_only_the_two_known_aws_doors_exist(tmp_path):
    """A third direct Bedrock launch site fails this inventory, however it is written."""
    doors = ["q-system/.q-system/scripts/bedrock_review.py", "q-system/.q-system/scripts/fleet-run.sh"]
    reader = "plugins/kipi-core/voiceloop/call_sites.py"   # searches for launches, starts none
    assert bedrock_doors(SCRIPTS.parents[2]) == sorted(doors + [reader])
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, capture_output=True)
    (tmp_path / "gates").mkdir()
    (tmp_path / "gates" / "third.py").write_text('run(["aws", "bedrock-runtime", "invoke-model"])\n')
    assert bedrock_doors(tmp_path) == ["gates/third.py"]

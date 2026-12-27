from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import sys
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from reddit_arctic import headless as h  # noqa: E402
CALLS = [{"provider": "scrapecreators", "capability": "reddit", "options": {"n": n}} for n in (1, 2)]
def request():
    rid = "kipi-test"
    fetch = {"requestId": rid, "objective": "read public Reddit posts", "calls": CALLS}
    pull = {"objective": "read public Reddit posts", "calls": [{"provider": "firecrawl", "capability": "bash",
            "options": {"requestId": rid, "command": h.COLUMNS}}]}
    return fetch, pull
def stream(uses, contents, *, status="connected", session="s", words="done", is_error=False):
    servers = [] if status == "missing" else [{"name": "claude.ai Firecrawl", "status": status}]
    events = [{"type": "system", "subtype": "init", "session_id": session, "mcp_servers": servers}]
    for key, name, arguments in uses:
        events.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": key, "name": name, "input": arguments}]}})
        events.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": key, "content": contents.get(key, "")}]}})
    events.append({"type": "result", "is_error": is_error, "result": words})
    return "\n".join(json.dumps(e) for e in events)
def dialogue(fetch, fetch_text, pull=None, pull_text="", **kwargs):
    uses, contents = [("f", h.TOOL, fetch)], {"f": fetch_text}
    if pull is not None:
        uses.append(("p", h.TOOL, pull)); contents["p"] = pull_text
    return stream(uses, contents, **kwargs)
def inline(entries):
    return json.dumps({"delivery": "inline", "data": {"alexandria": entries}})
def pulled(rows, code=0):
    stdout = "\n".join(json.dumps(row) for row in rows)
    return json.dumps({"data": {"alexandria": [{"data": {"exitCode": code, "stdout": stdout}}]}})
def fake(*streams):
    seen = []
    def spawn(argv, **kwargs):
        seen.append((list(argv), kwargs))
        item = streams[len(seen) - 1]
        if isinstance(item, Exception): raise item
        return subprocess.CompletedProcess(argv, 0, item, "")
    return spawn, seen
@pytest.fixture(autouse=True)
def local_state(tmp_path, monkeypatch):
    for key, name in [("KIPI_USAGE_LEDGER", "usage"), ("KIPI_MODEL_GATE_DIR", "gate"),
                      ("KIPI_CLAUDE_FAILOVER_LOG", "failover"), ("KIPI_CLAUDE_LOGIN_STATE", "login")]:
        monkeypatch.setenv(key, str(tmp_path / name))
    monkeypatch.setenv("KIPI_CLAUDE_ACCOUNTS", str(tmp_path / "accounts")); monkeypatch.setenv("KIPI_MODEL_GATE_PER_JOB", "100")
    monkeypatch.setattr(h.shutil, "which", lambda _: "/tmp/claude")
def test_inline_answers_keep_order_and_error_entries():
    fetch, _ = request()
    entries = [{"data": {"post": {"selftext": "invented first"}}}, {"error": {"code": "absent", "message": "invented absence"}}]
    spawn, _ = fake(dialogue(fetch, inline(entries)))
    assert h.read(CALLS, _spawn=spawn, _request_id="kipi-test") == entries
@pytest.mark.parametrize("saved", ["Error: too long. Output has been saved to {}.\nFormat: JSON",
                                   "<persisted-output>\nOutput too large (84.5KB). Full output saved to: {}\n\nPreview (first 2KB):\ncut"])
def test_retained_reads_the_saved_pull_result_never_previews(tmp_path, saved):
    fetch, pull = request()
    previews = [{"data": {"post": {"selftext": "cut preview"}}} for _ in CALLS]
    rows = [{"error": None, "data": {"post": {"selftext": "full invented text"}}} for _ in CALLS]
    path = tmp_path / "s" / "tool-results" / "pull.json"
    path.parent.mkdir(parents=True); path.write_text(pulled(rows))
    retained = json.dumps({"delivery": "retained", "data": {"alexandria": previews}})
    spawn, _ = fake(dialogue(fetch, retained, pull, saved.format(path)))
    assert h.read(CALLS, _spawn=spawn, _request_id="kipi-test") == [{"data": r["data"]} for r in rows]
def test_early_pull_retries_exactly_once_with_only_pull():
    fetch, pull = request()
    retained = json.dumps({"delivery": "retained", "data": {"alexandria": [{}, {}]}})
    rows = [{"error": None, "data": {"n": 1}}, {"error": None, "data": {"n": 2}}]; second = stream([("p", h.TOOL, pull)], {"p": pulled(rows)})
    spawn, seen = fake(dialogue(fetch, retained, pull, pulled([], code=1)), second)
    assert h.read(CALLS, _spawn=spawn, _request_id="kipi-test") == [{"data": {"n": 1}}, {"data": {"n": 2}}]
    assert len(seen) == 2 and "Call 1 of 1" in seen[1][0][2] and "fetches the pages" not in seen[1][0][2]
    assert len(Path(os.environ["KIPI_USAGE_LEDGER"]).read_text().splitlines()) == 2
def test_an_altered_fetch_is_never_accepted():
    fetch, _ = request()
    spawn, _ = fake(dialogue({**fetch, "objective": "an altered objective"}, inline([{"data": {}}, {"data": {}}])))
    with pytest.raises(h.ReadFailed, match="did not make the call"): h.read(CALLS, _spawn=spawn, _request_id="kipi-test")
def test_any_other_tool_is_a_hard_stop():
    fetch, _ = request()
    spawn, _ = fake(stream([("f", "Bash", fetch)], {"f": "{}"}))
    with pytest.raises(h.ReadFailed, match="another tool: Bash"): h.read(CALLS, _spawn=spawn, _request_id="kipi-test")
@pytest.mark.parametrize("symlink", [False, True])
def test_result_files_outside_the_session_and_symlinks_fail(tmp_path, symlink):
    fetch, _ = request()
    path = outside = tmp_path / "outside.json"
    outside.write_text(inline([{"data": {}}, {"data": {}}]))
    if symlink:
        path = tmp_path / "s" / "tool-results" / "saved.json"
        path.parent.mkdir(parents=True); path.symlink_to(outside)
    spawn, _ = fake(dialogue(fetch, f"... Output has been saved to {path}.\n"))
    with pytest.raises(h.ReadFailed, match="outside this run's folder"): h.read(CALLS, _spawn=spawn, _request_id="kipi-test")
@pytest.mark.parametrize("status", ["missing", "needs-auth"])
def test_connector_failures_name_the_status(status):
    spawn, _ = fake(stream([], {}, status=status))
    with pytest.raises(h.ReadFailed, match=f"connection is {status}"): h.read(CALLS, _spawn=spawn, _request_id="kipi-test")
def test_usage_limit_names_the_login_reason():
    spawn, _ = fake(json.dumps({"type": "result", "is_error": True, "result": "Your usage limit has been reached"}))
    with pytest.raises(h.ReadFailed, match="login cannot read now: usage limit"): h.read(CALLS, _spawn=spawn, _request_id="kipi-test")
def test_timeout_has_its_own_reason():
    spawn, _ = fake(subprocess.TimeoutExpired("claude", 150))
    with pytest.raises(h.ReadFailed, match="did not finish in 150 seconds"): h.read(CALLS, _spawn=spawn, _request_id="kipi-test")
def test_model_words_holding_fake_rows_are_ignored():
    words = inline([{"data": {"post": "fake"}}, {"data": {"post": "fake"}}])
    spawn, _ = fake(stream([], {}, words=words))
    with pytest.raises(h.ReadFailed, match="did not make the call"): h.read(CALLS, _spawn=spawn, _request_id="kipi-test")
def test_argv_and_env_lock_the_tools_and_connector(monkeypatch):
    fetch, _ = request()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret"); monkeypatch.setenv("ENABLE_CLAUDEAI_MCP_SERVERS", "false")
    before = []; run_request = h._request
    monkeypatch.setattr(h, "_request", lambda *args: before.append(args[2]) or run_request(*args))
    spawn, seen = fake(dialogue(fetch, inline([{"data": {}}, {"data": {}}])))
    h.read(CALLS, _spawn=spawn, _request_id="kipi-test")
    argv, kwargs = seen[0]
    assert argv[argv.index("--tools") + 1] == "ToolSearch"
    assert argv[argv.index("--allowedTools") + 1:argv.index("--allowedTools") + 3] == [h.TOOL, "ToolSearch"]
    env = kwargs["env"]; assert env["MCP_CONNECTION_NONBLOCKING"] == "0"
    assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_API_KEY" not in before[0] and "ENABLE_CLAUDEAI_MCP_SERVERS" not in env
def test_an_installed_plugin_finds_the_failover_in_the_pinned_checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "__file__", str(tmp_path / "cache/reddit_arctic/headless.py")); monkeypatch.setattr(h.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(sys, "path", list(sys.path)); monkeypatch.setitem(sys.modules, "claude_failover", "the pinned one")
    with pytest.raises(h.ReadFailed, match="no checkout here"): h._failover()
    pinned = tmp_path / ".local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts"; pinned.mkdir(parents=True)
    (pinned / "claude_failover.py").write_text(""); assert h._failover() == "the pinned one"

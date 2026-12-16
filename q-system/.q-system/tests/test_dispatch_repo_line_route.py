"""Dispatch routes by the DoR Repo: line, not only by the Linear project (ASK-5296).

SCAR. ASK-4943 said "Repo: kipi-system" in its Definition of Ready and sat on a
board project that maps to the ktlyst checkout. The worker read only the project,
cut a ktlyst worktree, and the agent was the first thing to notice. ASK-5041 and
ASK-5085 repeated it: three dispatches, zero diffs.

EVERY CASE USES FIXTURES. The registry is a temp file, the checkouts are temp
dirs, and the worker functions are cut out of the REAL linear-worker.sh picker
heredoc by AST, so no case reads a live registry or calls Linear. The control
cases (same-repo issue, issue with no Repo: line) are what make the refusals
mean something: a router that refuses everything would pass the refusal cases.
"""
import ast
import importlib.util
import json
import os
import pathlib
import re
import sys

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"
# REF HATCH: point at a pre-fix copy to watch the routing cases go red for the
# real reason (the old in_this_repo answering True), not for a missing name.
WORKER = pathlib.Path(os.environ.get("KIPI_WORKER_UNDER_TEST") or SCRIPTS / "linear-worker.sh")
CUT = ("project_of", "route_of", "in_this_repo", "has_local_checkout")


def load(file, name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def world(tmp_path, monkeypatch):
    skel = tmp_path / "kipi-system"
    ktl = tmp_path / "product"
    skel.mkdir()
    ktl.mkdir()
    reg = {
        "skeleton": {"path": str(skel), "linear_project": "kipi-system",
                     "remote": "https://github.com/o/kipi-system.git"},
        "instances": [{"name": "ktlyst", "path": str(ktl),
                       "dispatch": {"expected_remote": "https://github.com/o/ktlyst-saas-product.git"}}],
    }
    (skel / "instance-registry.json").write_text(json.dumps(reg))
    monkeypatch.setenv("KIPI_SKEL", str(skel))
    monkeypatch.setenv("KIPI_STATE_DIR", str(tmp_path / "state"))
    lr = load("linear_registry.py", "linear_registry_t5296")
    facts = lr.registry_facts(str(skel / "instance-registry.json"), str(skel))
    return lr, facts


def worker_ns(lr, facts, repo_project):
    """The worker's own routing functions, cut from the picker heredoc."""
    text = WORKER.read_text()
    blocks = [b for b in re.findall(r"<<'PY'\n(.*?)\nPY\n", text, flags=re.S) if "\ndef ready(" in b]
    assert len(blocks) == 1
    keep = [n for n in ast.parse(blocks[0]).body
            if isinstance(n, ast.FunctionDef) and n.name in CUT]
    missing = set(CUT) - {"route_of"} - {n.name for n in keep}
    assert not missing, f"linear-worker.sh no longer defines {sorted(missing)}"
    ns = {"lr": lr, "REPO_ROUTES": facts.get("repo_routes") or {}, "repo_project": repo_project,
          "local_by_project": lr.local_by_project(facts)}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "linear-worker.sh:route", "exec"), ns)
    return ns


def issue(ident, project, desc):
    return {"id": "u-" + ident, "identifier": ident, "title": "t",
            "description": "## Definition of Ready\n" + desc,
            "state": {"name": "Backlog", "type": "backlog"}, "startedAt": None,
            "project": {"name": project} if project else None,
            "labels": {"nodes": [{"name": "owner:sana"}]}}


ASK_4943 = issue("ASK-4943", "ktlyst", "**Repo: kipi-system.** The code is the worker.\n")


def test_repo_line_names_another_repo_is_not_dispatched_here(world):
    """RED on origin/main: the ktlyst worker took ASK-4943 because its project matched."""
    lr, facts = world
    assert worker_ns(lr, facts, "ktlyst")["in_this_repo"](ASK_4943) is False


def test_repo_line_routes_to_the_named_repo(world):
    lr, facts = world
    ns = worker_ns(lr, facts, "kipi-system")
    assert ns["in_this_repo"](ASK_4943) is True
    assert ns["has_local_checkout"](ASK_4943) is True


def test_repo_line_by_remote_name_resolves_to_the_board_project(world):
    lr, facts = world
    i = issue("ASK-1", "kipi-system", "Repo: `ktlyst-saas-product`\n")
    assert worker_ns(lr, facts, "kipi-system")["in_this_repo"](i) is False
    assert worker_ns(lr, facts, "ktlyst")["in_this_repo"](i) is True


@pytest.mark.parametrize("line", [
    "**Repo:** https://github.com/o/kipi-system",
    "Repo: o/kipi-system",
    "Repo: git@github.com:o/kipi-system.git",
])
def test_url_and_slug_spellings_route_home(world, line):
    """PR #1161 review minor 3: a URL or slug became a pseudo-project, UNREACHABLE."""
    lr, facts = world
    i = issue("ASK-4", "ktlyst", line + "\n")
    ns = worker_ns(lr, facts, "kipi-system")
    assert ns["route_of"](i) == "kipi-system"
    assert ns["in_this_repo"](i) is True


def test_wait_has_consumer_asks_the_routed_worker(world, monkeypatch):
    """PR #1161 review minor 2: the board project worker refuses a routed ticket,
    so the wait check must ask the worker the Repo: line names."""
    wc = load("wait-has-consumer.py", "wait_has_consumer_t5296b")
    monkeypatch.setattr(wc, "local_projects", lambda: {"kipi-system", "ktlyst"})
    monkeypatch.setattr(wc, "_ticket", lambda ident: ASK_4943)
    ok, why = wc._consumer_for_ticket("ASK-4943")
    assert ok is True, why


def test_unknown_repo_is_unreachable_and_named(world):
    lr, facts = world
    i = issue("ASK-2", "kipi-system", "Repo: some-repo-nobody-cloned\n")
    ns = worker_ns(lr, facts, "kipi-system")
    assert ns["in_this_repo"](i) is False
    assert ns["has_local_checkout"](i) is False
    assert ns["route_of"](i) == "some-repo-nobody-cloned"


@pytest.mark.parametrize("desc", [
    "Outcome: x\n",                                      # no Repo: line at all
    "Repo: kipi-system\n",                               # Repo: line naming its own repo
    "| ASK-4943 | DoR said `Repo: ktlyst` explicitly |\n",  # mid-line mention is prose
])
def test_negative_self_test_same_repo_and_dor_less_still_dispatch(world, desc):
    lr, facts = world
    i = issue("ASK-3", "kipi-system", desc)
    ns = worker_ns(lr, facts, "kipi-system")
    assert ns["in_this_repo"](i) is True
    assert ns["has_local_checkout"](i) is True


def test_wait_has_consumer_runs_the_new_route(world, monkeypatch):
    """The second reader of the worker rule must agree, not NameError on route_of."""
    wc = load("wait-has-consumer.py", "wait_has_consumer_t5296")
    ready_here, _ = wc._worker_ready(ASK_4943, "kipi-system")
    ready_there, _ = wc._worker_ready(ASK_4943, "ktlyst")
    assert (ready_here, ready_there) == (True, False)


def test_wait_has_consumer_routes_through_the_dispatch_overlay(world, tmp_path, monkeypatch):
    """PR #1161 review round 2: an overlay-only client repo named on a Repo: line
    must route to its worker in the wait check too, not to a pseudo-project."""
    client = tmp_path / "client-checkout"
    client.mkdir()
    overlay = tmp_path / "targets.json"
    overlay.write_text(json.dumps({"instances": [{
        "name": "clientco", "linear_project": "ClientCo", "path": str(client),
        "dispatch": {"enabled": True, "expected_remote": "https://github.com/o/clientco-app.git"}}]}))
    monkeypatch.setenv("KIPI_DISPATCH_TARGETS", str(overlay))
    i = issue("ASK-5", "kipi-system", "Repo: clientco-app\n")
    wc = load("wait-has-consumer.py", "wait_has_consumer_t5296c")
    monkeypatch.setattr(wc, "local_projects", lambda: {"kipi-system", "ClientCo"})
    monkeypatch.setattr(wc, "_ticket", lambda ident: i)
    ok, why = wc._consumer_for_ticket("ASK-5")
    assert ok is True and "ClientCo" in why, why

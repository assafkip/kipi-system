#!/usr/bin/env python3
"""Put one Linear ticket on the PRD OS road (ASK-3829).

    prd_road.py open ASK-n [--order ID] [--repo-root DIR] [--state-dir DIR]
                   [--from-diff BASE] [--work-order FILE] [--linear-json FILE]
    prd_road.py verify ASK-n [--order ID] [--repo-root DIR] [--state-dir DIR]
    prd_road.py seal ASK-n --pr N --repo OWNER/NAME [--order ID] [--repo-root DIR] [--state-dir DIR]
    prd_road.py findings ASK-n [--pr N --repo OWNER/NAME] [--order ID] [--repo-root DIR] [--state-dir DIR]
    prd_road.py build ASK-n [--order ID] [--pr N --repo OWNER/NAME] [--repo-root DIR] [--state-dir DIR]
    prd_road.py tiny ASK-n --pr N --repo OWNER/NAME [--order ID] [--repo-root DIR] [--linear-json FILE]

`open` makes the order from the ticket, a stated work order or an existing diff, loads it, approves
it, and runs its checks once on clean main in a copy. `verify` takes the committed change away in a
copy, where the checks have to go red, then runs the runner's verify. A change to tests or text
alone holds no code to take away: it passes with "nothing to break" in the answer, as the runner
does it, and whether such a test can fail is the review's question. Neither commits anything, and
neither sends anything to Linear or GitHub.
`seal` imports this commit's review, rejects pending minors/nits by rule (higher needs a person),
captures any required runtime receipt, closes the order and commits its records; `--state-dir` restores
the worker's state/order but is not passed to the runner: receipts belong in the commit. Nothing is pushed;
after a failed commit, the same command finishes it.
`findings` reads the refusal of the PR's head into the order and names what has no committed answer (exit 3).
`build` sends the open order, with any open review findings, to the fleet builder. It runs the
order's checks after the edit, commits nothing, and names the builder and every edited file.
`tiny` is the light road for an approved change of size S with no risk mark. It is called twice:
before the review it opens, verifies and commits the order and exits 2; after the approval the same
command seals. Any other new change is exit 3, before an order is written.

The exit code says who is at fault, because linear-worker.sh charges a ticket an attempt for one
of them only:
    0   passed
    3   REFUSED: the ticket or its change is at fault
    75  MACHINE: Linear, git, disk, a killed process, a crash. The same request can pass later.
    2   USAGE: the caller asked wrong or too early: the order is closed, the commit is not pushed,
        no model has read this commit yet, or other work goes first
Never 1: that is what Python gives a crash, and a crash is not the ticket's fault.
The last line of stdout is one JSON object with the same answer. Two exits 2 say there what goes on:
`next_order` when the order is closed (open it with --order), `next` with the next command: tiny's
push and review, its open/verify fallback after a refusal, or the real read a light approval needs.
"""
from __future__ import annotations   # launchd jobs run python 3.9 (py39_load_gate.py)

import argparse
import contextlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNNER, SPLIT = HERE / "issue_runner.py", HERE.parents[1] / "prd-os/scripts/prd_split.py"
SHOWN = 1500   # characters of a step's output that are printed
# issue_runner.py's words for a refusal that only passes on GitHub's: red, cancelled, or not pushed yet.
GITHUB_SAYS = ("before running anything", "passes on GitHub are not a proof", "GitHub cannot run the")
KILLED = (75, 137, 143)   # with a negative code: a check stopped from outside
# The tools exit 2 for these too, and they are about other work, an open PRD, an older order or an
# order this one depends on, or a commit GitHub does not have yet. A test holds each text to the tool that says it.
OTHER_WORK = (" is active (status=", "oldest work comes first", "is not closed yet",
              "so GitHub cannot run")
# What import-review says when this commit has no answer from a model yet. The last one is
# reviewer-floor.sh's own red, which every pull request carries from its first push.
TOO_EARLY = ("no kipi/reviewer-approved verdict on", "but this tree is at", "is pending (",
             "head moved during the import", "no model review ran", "no reviewer verdict at this head")
RULE = ("decided by rule, not by a person: the change is approved and nobody had answered this. A minor or a nit "
        "does not hold an approved change, and the spillover rule never queues one (fixed in the change or rejected with a reason).")
sys.path.insert(0, str(SPLIT.parent))
import prd_split  # noqa: E402
import check_budget  # noqa: E402
import issue_runner  # noqa: E402
import runtime_receipt  # noqa: E402
from tree_copy import moved, tree_copy  # noqa: E402


class Stop(Exception):
    """The ticket or its change is at fault. The two below are not the ticket's."""
    code, result = 3, "refused"

    def __init__(self, why="", **more):   # `more` goes into the answer, for a caller that is a script
        super().__init__(why)
        self.more = more


class Machine(Stop):
    code, result = 75, "machine"


class Usage(Stop):
    code, result = 2, "usage"


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True)
    if r.returncode:
        raise Machine(f"git {' '.join(args)}: exit {r.returncode}: {r.stderr.strip()}")
    return r.stdout.strip()


def _main(tree: Path) -> str:
    """The remote's default branch by the runner's own rule: 8 fleet repos have no `main` (ASK-8339)."""
    return issue_runner._upstream_ref(Path(tree)) or "origin/main"


def _run(argv: list[str], tree: Path, env: dict | None = None, seconds=None) -> subprocess.CompletedProcess:
    """subprocess.run, with the whole process group killed when this is stopped. A check runs under
    a shell under the runner; killing only the runner leaves the check writing in the copy."""
    p = subprocess.Popen(argv, cwd=str(tree), env=env, text=True, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = p.communicate(timeout=seconds)
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


def _stopped(signum, _frame):
    raise SystemExit(128 + signum)


def _env() -> dict:
    # The session's own project variable would send a deployed tool to the session's tree.
    return {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}


def _tool(name: str, argv: list[str], tree: Path) -> subprocess.CompletedProcess:
    if not Path(argv[0]).is_file():   # python exits 2 for it, and that would read as a refusal
        raise Machine(f"missing tool: {argv[0]}")
    started = time.monotonic()
    r = _run([sys.executable, *argv], tree, _env())
    out = (r.stdout + (r.stderr if r.returncode else "")).strip()
    print(f"[{name}] exit {r.returncode} in {time.monotonic() - started:.0f}s\n"
          f"{out if len(out) <= SHOWN else out[:SHOWN] + ' ...'}\n", flush=True)
    return r


def _step(name: str, argv: list[str], tree: Path) -> str:
    r = _tool(name, argv, tree)
    if r.returncode == 0:
        return r.stdout
    other = any(text in r.stderr for text in OTHER_WORK)
    # A check killed from outside says nothing about the ticket.
    killed = name == "verify" and re.search(r"check FAILED \(rc=(-\d+|75|137|143)\)", r.stderr)
    if name == "import-review" and r.returncode == 2:
        # The runner exits 2 also for a GitHub that does not answer. Only a reviewer's no is the ticket's.
        kind = (Usage if any(text in r.stderr for text in TOO_EARLY)
                else Stop if "was refused at" in r.stderr or "is failure (" in r.stderr else Machine)
    else:
        stale = name == "close" and "Re-run `issue_runner.py verify`" in r.stderr
        kind = Machine if r.returncode != 2 or killed else Usage if other or stale else Stop
    why = f"{name}: {r.stderr[-600:].strip()}"
    raise kind(why)


def _next_order(tree: Path, order: str) -> str:
    """The order that follows a closed one, whose own receipt stays. `reopen` cannot serve here: it
    needs the repair as a commit, and the worker opens before the build. One that is open is used on."""
    on_main = _git(tree, "ls-tree", "--name-only", _main(tree), ".prd-os/issues/").splitlines()
    stem, n = re.sub(r"-again-\d+$", "", order), 2
    while _closed(tree, name := f"{stem}-again-{n}") or (
            (rel := f".prd-os/issues/{name}.md") in on_main and not (tree / rel).exists()):
        n += 1
    return name


def _runner(tree: Path, state_dir) -> list[str]:
    return [str(RUNNER), "--repo-root", str(tree), *(["--state-dir", str(state_dir)] if state_dir else [])]


def open_order(tree, ticket, *, order=None, state_dir=None, from_diff=None, work_order=None, linear_json=None) -> dict:
    tree, order = Path(tree), order or ticket
    spec = tree / ".prd-os/issues" / f"{order}.md"
    # Resolved first: the splitter reads a BASE git does not know as "no diff".
    base = from_diff or _git(tree, "merge-base", "HEAD", _main(tree))
    base = _git(tree, "rev-parse", "--verify", base + "^{commit}")
    made = not spec.exists()
    if not made:
        status = re.search(r"(?m)^status:\s*(\S+)", spec.read_text())
        if status and status.group(1) == "closed":
            name = _next_order(tree, order)
            raise Usage(f"{order} is closed: it belongs to an earlier change; go on with --order {name}", next_order=name)
        print(f"order {order} is there already; skipping split")
    else:
        try:
            prd_split.order_id(ticket, order)
        except ValueError as exc:
            raise Usage(str(exc)) from exc
        try:
            # On its own: the splitter exits 2 for a dead Linear and for a bad ticket alike.
            payload = prd_split._load_linear_payload(prd_split.load_config(tree, strict=True), ticket, linear_json)
        except Exception as exc:
            raise Machine(f"cannot get the Linear payload: {exc}") from exc
        with tempfile.TemporaryDirectory(prefix="kipi-road-payload-") as tmp:
            payload_file = Path(tmp) / "payload.json"
            payload_file.write_text(json.dumps(payload))
            argv = [str(SPLIT), "--repo-root", str(tree), "--from-linear", ticket, "--order", order,
                    "--linear-json", str(payload_file), "--from-diff", base]
            if work_order:
                argv += ["--work-order", str(work_order)]
            _step("split", argv, tree)
    run = _runner(tree, state_dir)
    try:
        loaded = json.loads(_step("load", [*run, "load", order], tree))
        _step("approve", [*run, "approve"], tree)
        issue_runner.issue_findings.take_over(tree, order, state_dir)
    except Stop:
        if made:
            spec.unlink()   # or the next open skips the split and misses the repaired ticket
        raise
    # This reports and never refuses: a ticket often names a test file that is green on main until
    # its new case is written. `verify` is what proves the test can fail.
    on_main = []
    with tree_copy(tree) as copy:
        _git(Path(copy), "checkout", "-q", "--force", "--detach", base)
        _git(Path(copy), "clean", "-fdq")
        for command in loaded["required_checks"]:
            r = _run(["bash", "-c", moved(command, str(tree), copy)], Path(copy), _env())
            on_main.append({"command": command, "returncode": r.returncode})
            print(f"on main: {'RED' if r.returncode else 'green'} (rc={r.returncode}): {command}")
    return {"order": order, "spec": str(spec.relative_to(tree)), "base": base,
            "on_main": on_main, "red_on_main": any(r["returncode"] for r in on_main)}


def _clean_code(tree: Path) -> None:
    if dirty := _git(tree, "status", "--porcelain", "--", ".", ":!.prd-os", ":!.claude/state"):
        raise Usage(f"uncommitted change, commit it first: {dirty[:300]}")


def _red_mark(tree) -> Path:
    shared = _git(Path(tree), "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(shared) / "kipi-order-red" / _git(Path(tree), "rev-parse", "HEAD")


def _leave_red(left: Path, exc: Stop) -> None:
    # Usage and Machine say nothing about the commit. What GitHub's run says is asked of GitHub at the push.
    if type(exc) is Stop and not any(text in str(exc) for text in GITHUB_SAYS):
        left.parent.mkdir(exist_ok=True)
        left.write_text(f"{exc}\n")


def verify_order(tree, ticket, *, order=None, state_dir=None) -> dict:
    """A refused order leaves its commit behind: prepush-approved-head.py lets a repair onto that commit."""
    # One file per commit, in the git folder every worktree shares. One record per box was lost when the repair
    # was verified before its push, and nobody found the box of pr-owner.py (PR 1943, round 1).
    left = _red_mark(tree)
    try:
        answer = _verify(tree, ticket, order=order, state_dir=state_dir)
    except Stop as exc:
        _leave_red(left, exc)
        raise
    left.unlink(missing_ok=True)
    return answer


def _verify(tree, ticket, *, order=None, state_dir=None) -> dict:
    tree, order = Path(tree), order or ticket
    run = _runner(tree, state_dir)
    state = json.loads(_step("status", [*run, "status"], tree))
    if state.get("issue_id") != order:
        raise Usage(f"no open order {order}; run open first")
    base, own = _git(tree, "merge-base", "HEAD", _main(tree)), ("--", ".", ":!.prd-os")
    # The checks run on the tree and the receipt names the commit, so the two have to be the same.
    _clean_code(tree)
    if not _git(tree, "diff", "--name-only", base, "HEAD", *own):
        raise Stop("the branch holds no change")
    # Judged here: the runner insists on a break only for an order with `work_order:`. One split
    # from a ready ticket before the build has none, and could close with a test that cannot fail.
    broke = _tool("break", [*run, "mutant", "without-the-change", "--revert-change"], tree)
    result = "red without the change"
    if broke.returncode == 0:
        codes = json.loads(broke.stdout)["returncodes"]
        if any(c < 0 or c in KILLED for c in codes):
            raise Machine(f"a check was killed: {codes}")
        if not any(codes):
            # A page is no code: its check says that it opens, and the old page opened too (ASK-3829).
            if not (result := check_budget.kind_without("test", tree)):
                raise Stop("the test stays green with the change undone, so it does not test the change")
    elif broke.returncode == 2 and "nothing to take away" in broke.stderr:
        result = "nothing to break"
    else:
        kind = Machine if broke.returncode != 2 else Stop
        raise kind(f"break: {broke.stderr[-600:].strip()}")
    verified = json.loads(_step("verify", [*run, "verify"], tree))
    return {"order": order, "break": result, "verified": verified["at"]}


def _records(tree: Path, order: str) -> tuple[list[str], str | None]:
    """(this order's own records that are not committed, its receipt). A row names its order in the
    ledgers, so another lane's row stays out. `git status` also finds them after a failed commit, and
    with --ignored in a project whose .gitignore names every .jsonl."""
    mine, receipt = [], None
    named = re.compile(rf"\.prd-os/(issues/{re.escape(order)}\.md|reviews/{re.escape(order)}-((standard|adversarial)-r\d+\.md|runtime-receipt\.json))")
    dirty = _git(tree, "status", "--porcelain", "--ignored", "--untracked-files=all", "--", ".prd-os").splitlines()
    for name in (row.split(maxsplit=1)[1] for row in dirty):
        ledger = re.match(r"\.prd-os/(receipts|gates)\.(d/|jsonl$)", name)
        if named.fullmatch(name) or ledger and any(
                json.loads(line).get("issue_id") == order
                for line in (tree / name).read_text().splitlines() if line.strip()):
            mine.append(name)
            receipt = name if ledger and ledger[1] == "receipts" else receipt
    return mine, receipt


def _closed(tree: Path, order: str) -> bool:
    spec = tree / ".prd-os/issues" / f"{order}.md"
    return spec.exists() and bool(re.search(r"(?m)^status:\s*closed\s*$", spec.read_text()))


def _finding_rows(tree: Path, order: str, verb="list") -> list[dict]:
    r = _run([sys.executable, str(HERE / "issue_findings.py"), verb, order], tree, _env())
    if r.returncode: raise Machine(f"issue_findings: exit {r.returncode}: {r.stderr[-600:].strip()}")
    return json.loads(r.stdout)


def _decide(tree: Path, order: str) -> None:
    rows, head = _finding_rows(tree, order), _git(tree, "rev-parse", "HEAD")
    why = {f["id"]: f["why"] for f in _finding_rows(tree, order, "unready")}
    # An answer to an earlier review is not the approval's: the reviewer has to have seen it.
    bad = [f for f in rows if f["id"] in why and (f.get("severity") not in ("minor", "nit")
           if f["disposition"] == "pending" else f.get("review") not in (None, head))]
    if bad:   # Decide nothing until every pending finding can be decided by the same rule.
        raise Stop("; ".join([
            *(f"{f['id']} ({f.get('severity')}, {f.get('affected_path')}): {why[f['id']]}" for f in bad),
            f"the next repair run answers each with issue_findings.py set-disposition {order} <id> "
            f"accepted|rejected and commits .prd-os/reviews/{order}-answers.json with the repair"]))
    for f in (f for f in rows if f["disposition"] == "pending"):
        r = _run([sys.executable, str(HERE / "issue_findings.py"), "set-disposition", order,
                  f["id"], "rejected", "--rationale", RULE, "--after-approval"], tree, _env())
        if r.returncode:
            raise Machine(f"set-disposition {f['id']}: exit {r.returncode}: {r.stderr[-600:].strip()}")


def _decided(tree: Path, order: str) -> list[dict]:
    return [{"id": f["id"], "severity": f.get("severity"), "path": f.get("affected_path")}
            for f in _finding_rows(tree, order) if f.get("rationale") == RULE]


def _runtime_receipt(tree: Path, order: str) -> str:
    """A receipt of the order's own check, run in a copy. Never its run_step: that one acts on the
    deployed checkout after the merge, and a copy does not hold it back. The step of
    ASK-4617-push-chief installs a push hook in another repository (review of PR 1822)."""
    fm = issue_runner._parse_frontmatter((tree / ".prd-os/issues" / f"{order}.md").read_text())
    command = next((c for c in fm.get("required_checks") or [] if not issue_runner.ABS_PATH_RE.search(c)
                    and not runtime_receipt.command_is_source_only(c)
                    and any(issue_runner._match(p, f) for p in fm.get("allowed_files") or []
                            for f in runtime_receipt._repo_files_named(c, tree))), None)
    if command is None: raise Stop(f"{order} has no check that runs one of its own files")
    kept = tree / ".prd-os/reviews" / f"{order}-runtime-receipt.json"
    kept.parent.mkdir(parents=True, exist_ok=True)
    print(f"runtime receipt: running {command}", flush=True)
    with tree_copy(tree) as copy:
        r = _run([sys.executable, str(HERE / "runtime_receipt.py"), "capture", "--out", str(kept.resolve()),
                  "--", "bash", "-c", command], Path(copy), _env())
        data = json.loads(kept.read_text())
        # A public receipt must not disclose the temporary checkout or the user's home.
        data["output"] = data["output"].replace(str(copy), "<tree>").replace(str(Path.home()), "~")
        kept.write_text(json.dumps(data, indent=2) + "\n")
    # Judged by its exit code, as `verify` judges the same check. FAIL lines are not read: the receipt
    # holds the last 8000 characters, so the length of the output would decide (review of PR 1822).
    if not r.returncode: return kept.relative_to(tree).as_posix()
    kept.unlink(missing_ok=True)
    if any(c < 0 or c in KILLED for c in (r.returncode, data.get("exit_code", r.returncode))):
        raise Machine(f"runtime receipt command was killed (exit {data.get('exit_code', r.returncode)}): {command}")
    raise Stop(f"runtime receipt command failed, exit {r.returncode}: {data['output'][-300:]}")


def _review_command(tree, order, pr) -> str:
    light = "" if check_budget.kind_without("reads", tree) else "KIPI_REVIEW_LIGHT=0 "
    return (f"{light}bash q-system/.q-system/scripts/pr-review-agent.sh "
            f"{pr} --repo {shlex.quote(str(tree))} --issue {re.match(r'[A-Z]+-[0-9]+', order)[0]} --post")


def close_order(tree, order, run, pr, repo) -> dict:
    tree = Path(tree)
    try:
        _step("import-review", [*run, "import-review", "--pr", str(pr), "--repo", repo], tree)
    except Usage as exc:
        if "no model review ran" not in str(exc):
            raise
        # A light approval is not taken: the receipt would say `reviewed`, and nobody read the change.
        again = _review_command(tree, order, pr)
        raise Usage(f"{exc}; run: {again}", next=again) from exc
    _decide(tree, order)
    _step("triage", [*run, "triage"], tree)
    # The approval of this commit is what ticks the boxes. Only this section: a ticket's list of later
    # parts has boxes too, and those did not ship.
    spec = tree / ".prd-os/issues" / f"{order}.md"
    fm = issue_runner._parse_frontmatter(spec.read_text())
    try:
        receipt = _runtime_receipt(tree, order) if runtime_receipt.claims_runtime_control(fm.get("title")) else None
    except Stop as exc:
        _leave_red(_red_mark(tree), exc)   # `verify` was green, so nothing else says that this head needs a repair
        raise
    spec.write_text(re.sub(r"(?ms)^## Deliverables[ \t]*\n.*?(?=^## |\Z)",
                  lambda m: re.sub(r"(?m)^- \[ \]", "- [x]", m.group()), spec.read_text(), count=1))
    return json.loads(_step("close", [*run, "close", *(["--runtime-receipt", receipt] if receipt else [])], tree))


def findings_order(tree, ticket, *, pr=None, repo=None, order=None, state_dir=None) -> dict:
    """What the reviews of this change still want answered. With --pr it first reads the refusal of the PR's head."""
    order = order or ticket
    ledger = issue_runner._findings_path(issue_runner.Paths(tree), order)
    kept = Path(state_dir or tree / ".claude/state") / "findings.jsonl"   # git ignores the ledger; seal reads this one too
    # The newer one: the close, in its own checkout, may have read findings that a tree kept from before does not have.
    if kept.is_file() and (not ledger.exists() or kept.stat().st_mtime > ledger.stat().st_mtime):
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_bytes(kept.read_bytes())
    if pr:
        r = _tool("import-review", [*_runner(tree, state_dir), "import-review", "--pr", str(pr), "--repo", repo or ""], tree)
        if '"verdict": "refused"' not in r.stdout:
            raise Machine(f"the refusal of PR {pr} could not be read: {r.stderr[-600:].strip()}")
    rows = {f["id"]: f for f in _finding_rows(tree, order)}
    if ledger.exists():
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_bytes(ledger.read_bytes())
    if due := [{**{k: rows[f["id"]].get(k) for k in ("severity", "affected_path", "body")}, **f}
               for f in _finding_rows(tree, order, "unready")]:
        raise Stop("; ".join(f"{f['id']} ({f['severity']}, {f['affected_path']}): {f['why']}" for f in due), findings=due,
                   tool=str(HERE / "issue_findings.py"))
    return {"order": order}


def build_order(tree, ticket, *, pr=None, repo=None, order=None, state_dir=None) -> dict:
    tree, order = Path(tree), order or ticket
    spec = tree / ".prd-os/issues" / f"{order}.md"
    if not spec.is_file() or _closed(tree, order):
        raise Usage(f"no open order {order}; run open first")
    _clean_code(tree)
    findings = []
    try:
        findings_order(tree, ticket, pr=pr, repo=repo, order=order, state_dir=state_dir)
    except Stop as exc:
        if type(exc) is not Stop or "findings" not in exc.more:
            raise
        findings = exc.more["findings"]
    if done := [f["id"] for f in findings if "is not committed in" in f["why"]]:
        raise Usage(f"{', '.join(done)}: answered already, commit the answers first; the builder would repair them again")
    _, fm, text = issue_runner._load_spec(issue_runner.Paths(tree), order)
    checks = fm.get("required_checks") or []
    prompt = text + "\n\nOpen review findings:\n" + "\n".join(
        f"{f['id']} ({f.get('severity')}, {f.get('affected_path')}): {f.get('body', '')}" for f in findings)
    prompt += ("\nLook for the same fault everywhere and repair each place."
               f"\nRequired checks: {'; '.join(checks)}"
               "\nEdit the files; commit nothing; keep the change small; do not weaken a test.")
    ids = [f["id"] for f in findings]
    scripts = HERE.parents[2] / "q-system/.q-system/scripts"
    if not (scripts / "fleet-run.sh").is_file():
        scripts = Path.home() / ".local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts"
    routed = _run([sys.executable, str(scripts / "model_route.py"), "pick", "--job", "worker"], tree, _env())
    if routed.returncode or not routed.stdout.strip():
        raise Machine(f"model_route: exit {routed.returncode}: {routed.stderr[-600:].strip()}")
    model = routed.stdout.strip().splitlines()[-1]
    door = os.environ.get("KIPI_BUILD_DOOR") or scripts / "fleet-run.sh"
    more = {"built_by": model, "edited": [], "findings": ids}
    tail = lambda r: "\n".join((r.stdout + r.stderr).splitlines()[-8:])
    changed = lambda: {row.split(maxsplit=1)[1] for row in _git(
        tree, "status", "--porcelain", "--no-renames", "--untracked-files=all", "--", ".", ":!.claude/state").splitlines()}
    before, limit = changed(), 2 * int(os.environ.get("KIPI_BUILD_SECONDS") or 1800)   # two builders, one after the other
    try:
        r = _run(["bash", str(door), "build", "--model", model, "--dir", str(tree), "--", prompt], tree, _env(), limit)
        print(r.stdout + r.stderr, file=sys.stderr, flush=True)   # what was dropped (NOT KEPT) is said only there
        took = re.search(r"(?m)^fleet-run: built on (\S+) after: (.*)$", r.stdout)
        more["built_by"] = took[1] if took else model
        more["edited"] = sorted(changed() - before)
        if r.returncode in (2, 75) and not more["edited"]:   # 2: the door itself could not start
            raise Machine(f"the builder ended with exit {r.returncode} and made no edit:\n{tail(r)}")
        if r.returncode or not more["edited"]:
            raise Stop((f"the builder ended with exit {r.returncode}" if r.returncode else "the builder made no edit")
                       + f"; the repair is now by hand:\n{tail(r)}")
        for command in checks:
            done = _run(["bash", "-c", command], tree, _env())
            if done.returncode < 0 or done.returncode in KILLED:
                raise Machine(f"a required check was stopped from outside (exit {done.returncode}): {command}")
            if done.returncode:
                raise Stop(f"required check failed (exit {done.returncode}): {command}\n{tail(done)}\n"
                           "the repair is now by hand: a second builder on the same edits hides who wrote what")
    except subprocess.TimeoutExpired as exc:
        raise Machine(f"the builder did not end in {limit} seconds", **{**more, "edited": sorted(changed() - before)}) from exc
    except Stop as exc:
        exc.more = {**exc.more, **more}
        raise
    return {"order": order, **more, **({"why": took[2]} if took else {})}


def seal_order(tree, ticket, *, pr, repo, order=None, state_dir=None) -> dict:
    tree, order = Path(tree), order or ticket
    # git ignores the findings ledger, so its answers would be lost with the worker's tree.
    ledger = issue_runner._findings_path(issue_runner.Paths(tree), order)
    answers = Path(state_dir) / "findings.jsonl" if state_dir else None
    if state_dir and not _closed(tree, order):
        _clean_code(tree)
        kept = Path(state_dir) / "active-issue.json"
        held = json.loads(kept.read_text()) if kept.is_file() else {}
        if held.get("issue_id") != order: raise Usage(f"no open order {order} in {state_dir}; run open first")
        own = issue_runner.Paths(tree).state_path
        current = json.loads(own.read_text()) if own.exists() else {}
        other = current.get("issue_id")
        if other not in (None, order):
            raise Usage(f"the tree already holds open order {other}")
        if other != order or current.get("receipts", {}).get("verified") != held.get("receipts", {}).get("verified"):
            own.parent.mkdir(parents=True, exist_ok=True)
            own.write_bytes(kept.read_bytes())   # the kept state stays, so a lost tree can be sealed again
        spec = tree / ".prd-os/issues" / f"{order}.md"
        if not spec.exists() and (kept.parent / "order.md").is_file():
            spec.parent.mkdir(parents=True, exist_ok=True)
            spec.write_bytes((kept.parent / "order.md").read_bytes())
        if not ledger.exists() and answers.is_file():
            ledger.parent.mkdir(parents=True, exist_ok=True)
            ledger.write_bytes(answers.read_bytes())
    run = _runner(tree, None)
    state = json.loads(_step("status", [*run, "status"], tree))
    if state.get("issue_id") == order:
        _clean_code(tree)
        if not state.get("receipts", {}).get("verified"):
            raise Usage(f"{order} is not verified; run verify first")
        try:
            close_order(tree, order, run, pr, repo)
        finally:   # a seal that stopped is tried again too, and maybe in a new tree
            if answers and ledger.exists():
                answers.write_bytes(ledger.read_bytes())
    elif not _closed(tree, order):
        raise Usage(f"no open order {order}; run open first")
    paths, receipt = _records(tree, order)
    if not receipt:
        raise Usage(f"{order} is closed already, and no receipt of it waits for a commit here")
    decided = _decided(tree, order)
    message = f"Order closed: {order} ({ticket})"
    if decided: message += ("\n\nRejected by rule after the approval, no person answered them: "
                            + ", ".join(f"{f['id']} ({f['severity']})" for f in decided))
    _git(tree, "add", "--force", "--", *paths)   # exact names of this order's records, ignored or not
    _git(tree, "commit", "-q", "-m", message, "--", *paths)
    return {"order": order, "commit": _git(tree, "rev-parse", "HEAD"), "receipt": receipt, "decided": decided}


def tiny_order(tree, ticket, *, pr, repo, order=None, linear_json=None) -> dict:
    tree, order = Path(tree), order or ticket
    if _closed(tree, order):   # the last run closed it and its commit failed
        return seal_order(tree, ticket, pr=pr, repo=repo, order=order)
    _clean_code(tree)
    base = _git(tree, "merge-base", "HEAD", _main(tree))
    if not _git(tree, "diff", "--name-only", base, "HEAD", "--", ".", ":!.prd-os"):
        raise Stop("the branch holds no change")
    spec, rel = tree / ".prd-os/issues" / f"{order}.md", f".prd-os/issues/{order}.md"
    paths = issue_runner.Paths(tree)
    state = issue_runner._read_state(paths)
    held = state.get("issue_id") == order and spec.exists()
    on_base = _git(tree, "ls-tree", "--name-only", base, "--", rel)
    if reason := check_budget.tiny_problem(tree, own_order=None if on_base else rel):
        # No answer about the size or the risk is not the ticket's fault.
        unknown = re.search(r"could not c(heck|lassify)|strict numbers apply", reason)
        why = (f"not a tiny change: {reason}; use open, verify and seal, and commit the order's file before "
               "the review: the road judge takes no order written after it")
        if unknown: raise Machine(why)
        verb = "verify" if held else "open"   # open takes an order file that is there, verify needs it loaded
        raise Stop(why, next=f"prd_road.py {verb} {ticket} --order {order}")
    step = f"git -C {shlex.quote(str(tree))} push origin HEAD && {_review_command(tree, order, pr)}"
    # Every file counts, not only the allowed ones: verify refuses a file outside the order, and
    # without it a whole review was paid before the close said so (review of PR 1850).
    if not (held and state.get("receipts", {}).get("verified") and issue_runner._verified_tree_drift(paths, state) == []
            and not _git(tree, "diff", "--name-only", state["verified_tree"], "HEAD", "--", ".", ":!.prd-os")):
        # Said before the long work: a light approval, which this size gets by itself, closes nothing (PR 1846).
        who = "the review" if check_budget.kind_without("reads", tree) else "a model"
        print(f"{who} has to read the commit that holds the order; when this is done, run: {step}", flush=True)
        if not held: open_order(tree, ticket, order=order, from_diff=base, linear_json=linear_json)
        verify_order(tree, ticket, order=order)
    committed = _git(tree, "show", f"HEAD:{rel}") if _git(tree, "ls-tree", "HEAD", "--", rel) else None
    now = issue_runner._parse_frontmatter(spec.read_text())
    then = issue_runner._parse_frontmatter(committed) if committed is not None else {}
    fields = ("allowed_files", "disallowed_files", "bypass_check")
    if committed is None or any(now.get(k) != then.get(k) for k in fields):
        _git(tree, "add", "--", rel)
        _git(tree, "commit", "-q", "-m", f"Order opened: {order} ({ticket})", "--", rel)
        raise Usage("The order is committed; push it and request a review.", next=step)
    try:
        return seal_order(tree, ticket, pr=pr, repo=repo, order=order)
    except Usage as exc:
        if str(exc).startswith("import-review:") and "next" not in exc.more and "is pending (" not in str(exc):
            exc.more["next"] = step
        raise


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="road", required=True)
    path = lambda p: str(Path(p).resolve())
    for name, func in (("verify", verify_order), ("seal", seal_order), ("tiny", tiny_order), ("findings", findings_order), ("build", build_order), ("open", open_order)):
        p = sub.add_parser(name)
        p.set_defaults(func=func)
        p.add_argument("ticket", metavar="ASK-n")
        p.add_argument("--order", help="the order's id when it is not the ticket's")
        p.add_argument("--repo-root", type=path)
        if name in ("open", "verify", "seal", "findings", "build"):
            p.add_argument("--state-dir", type=path)
        if name in ("seal", "tiny", "findings", "build"):
            p.add_argument("--pr", type=int, required=name not in ("findings", "build"))
            p.add_argument("--repo", required=name not in ("findings", "build"), metavar="OWNER/NAME")
        if name in ("tiny", "open"):
            p.add_argument("--linear-json", type=path, metavar="FILE",
                           help="the ticket, without asking Linear")
    p.add_argument("--from-diff", metavar="BASE", help="make the order from the diff since BASE")
    p.add_argument("--work-order", type=path, metavar="FILE")
    args = ap.parse_args(argv)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _stopped)
    answer = {"road": args.road, "ticket": args.ticket}
    try:
        options = {k: v for k, v in vars(args).items() if k not in ("road", "ticket", "repo_root", "func")}
        tree = args.repo_root or _git(Path.cwd(), "rev-parse", "--show-toplevel")
        got = args.func(Path(tree).resolve(), args.ticket, **options)
    except Stop as exc:
        code, answer = exc.code, {**answer, "result": exc.result, "why": str(exc), **exc.more}
    except Exception as exc:
        traceback.print_exc()
        code, answer = 75, {**answer, "result": "machine", "why": str(exc) or type(exc).__name__}
    else:
        code, answer = 0, {**answer, "result": "passed", **got}
    print(json.dumps(answer), flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

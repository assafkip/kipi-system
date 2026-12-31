#!/usr/bin/env python3
"""spec-merge-gate.py: a PR whose dsse spec is not closed at its head does not merge (ASK-4947).

Three layers, all in a temp dir with a fake gh on PATH; nothing reaches GitHub.
1. verdict(), pure: the brief's three cases plus the edges that decide them.
2. The CLI end to end against the fake gh: exit 2 names the spec, exit 0 is silent.
3. pr-verdict-lib.sh automerge_arm (linear-worker.sh, converge.sh): a refused spec
   never sends `gh pr merge --auto`, and a closed one does.
The scar: chief PR #395 merged with .prd-os/issues/gs-runtime-checkout.md in-progress.
"""
from __future__ import annotations

import functools
import importlib.util
import json
import os
import runpy
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
GATE = SCRIPTS / "spec-merge-gate.py"
LIB = SCRIPTS / "pr-verdict-lib.sh"

spec = importlib.util.spec_from_file_location("spec_merge_gate", GATE)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

FAILS: list[str] = []
PASSED: list[str] = []
BEGAN = time.perf_counter()


def check(name, got, want):
    if got == want:
        PASSED.append(name)
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name}: got {got!r}, want {want!r}")
        FAILS.append(name)


def ending(fails, passed, seconds):
    """What this file prints last: a count when green and when red. issue_runner.py skips a run without one, so
    a broken copy that turned this file red read as caught by nobody (PR 1842)."""
    if not fails:
        return f"all spec-merge-gate checks passed\n{len(passed)} passed in {seconds:.2f}s"
    return "\n".join([f"FAIL: {len(fails)} check(s): " + "; ".join(fails),
                      *(f"FAILED {Path(__file__).name}::" + "_".join(name.split()) for name in fails),
                      f"{len(fails)} failed, {len(passed)} passed in {seconds:.2f}s"])


def pr(branch="gs/gs-runtime-checkout", title="Pinned runtime checkout", body=""):
    return {"number": "395", "head": "a75249aa0000", "branch": branch, "title": title, "body": body}


def reader(statuses):
    return lambda sid: statuses.get(sid, "missing")


CODE = [("modified", "scripts/runtime_checkout.py"), ("modified", "tests/test_gs.py")]

print("-- verdict(), the brief's three cases")
why = g.verdict(pr(), CODE, {"gs-runtime-checkout", "gs-other"}, reader({"gs-runtime-checkout": "in-progress"}))
check("PR whose branch names an in-progress spec is refused", why.startswith("spec-merge-gate: REFUSED PR #395"), True)
check("... and the refusal names the spec and its status",
      ".prd-os/issues/gs-runtime-checkout.md reads status: in-progress" in why, True)
check("the same PR with the spec closed merges",
      g.verdict(pr(), CODE, {"gs-runtime-checkout"}, reader({"gs-runtime-checkout": "closed"})), "")
split = [("added", ".prd-os/issues/a-one.md"), ("added", ".prd-os/issues/a-two.md"), ("added", ".prd-os/prds/p.md")]
check("a split PR that adds open specs merges",
      g.verdict(pr(branch="plan/split-p", title="PRD p split into 2 issues"), split, {"a-one", "a-two"},
                reader({"a-one": "open", "a-two": "open"})), "")

print("-- verdict(), several PRs on one ticket (ASK-4947)")
tick, two = pr("sana/ask-7444-janitor", "A janitor rule (ASK-7444)"), ("added", ".prd-os/issues/ASK-7444-janitor.md")
ids = {"ASK-7444", "ASK-7444-janitor"}
shut = {"ASK-7444": "closed"}
asked = functools.partial(g.verdict, own_order=True)
said = asked(tick, CODE, ids, reader(shut))
check("an order that another PR closed does not cover this one", "another PR closed it" in said, True)
check("... and the line names both ways out", ("reopen ASK-7444 " in said, "ASK-7444-<word>.md" in said), (True, True))
check("... and an unattended road, which can bring no order, is not held for it",
      g.verdict(tick, CODE, {"ASK-7444"}, reader(shut)), "")
check("the ticket's order closed in this PR merges",
      asked(tick, CODE + [("modified", ".prd-os/issues/ASK-7444.md")], {"ASK-7444"}, reader(shut)), "")
check("a PR of notes only needs no order of its own",
      asked(tick, [("added", ".prd-os/reviews/ASK-7444/n.json")], {"ASK-7444"}, reader(shut)), "")
check("a second order, closed here, merges while the first PR's order is still open",
      asked(tick, CODE + [two], ids, reader({"ASK-7444": "in-progress", "ASK-7444-janitor": "closed"})), "")
check("... also when the body refers to the ticket, as PR #1644 does",
      asked({**tick, "body": "Refs ASK-7444"}, CODE + [two], ids,
                reader({"ASK-7444": "in-progress", "ASK-7444-janitor": "closed"})), "")
for state in ("open", "in-progress"):
    check(f"a second order that reads {state} is refused",
          f"ASK-7444-janitor.md reads status: {state}" in
          asked(tick, CODE + [two], ids, reader({**shut, "ASK-7444-janitor": state})), True)
check("another ticket's order does not stand in for this one",
      "ASK-7444.md reads status: in-progress" in
      asked(tick, CODE + [("added", ".prd-os/issues/ASK-74.md")], ids | {"ASK-74"},
                reader({"ASK-7444": "in-progress", "ASK-74": "closed"})), True)

half = CODE + [two], ids, reader({"ASK-7444": "in-progress", "ASK-7444-janitor": "closed"})
check("... and an unattended road still refuses while the ticket's order is in progress (PR 1688, second reader)",
      "ASK-7444.md reads status: in-progress" in g.verdict(tick, *half), True)
sub = pr("sana/ask-7444", "The janitor (ASK-7444-janitor)"), CODE + [("modified", ".prd-os/issues/ASK-7444.md")], ids, \
    reader({**shut, "ASK-7444-janitor": "open"})
check("a second order that the title names is judged, whoever asks, when the PR brings only the first",
      ["ASK-7444-janitor.md reads status: open" in v(*sub) for v in (asked, g.verdict)], [True, True])

print("-- verdict(), the edges")
in_diff = CODE + [("modified", ".prd-os/issues/gs-x.md")]
check("a spec in the diff that reads in-progress is refused, whatever the branch says",
      "gs-x.md reads status: in-progress" in g.verdict(pr(branch="feat/y", title="y"), in_diff, {"gs-x"},
                                                      reader({"gs-x": "in-progress"})), True)
check("a code PR editing an existing open spec is refused (it is not a split)",
      "gs-x.md reads status: open" in g.verdict(pr(branch="feat/y", title="y"), in_diff, {"gs-x"},
                                                reader({"gs-x": "open"})), True)
filed = CODE + [("added", ".prd-os/issues/gs-followup.md")]
check("a code PR that files a new open follow-up spec merges",
      g.verdict(pr(branch="feat/y", title="y"), filed, {"gs-followup"}, reader({"gs-followup": "open"})), "")
check("an open spec the branch names is refused even when this PR adds it",
      "gs-followup.md reads status: open" in g.verdict(pr(branch="gs/gs-followup", title="y"), filed, {"gs-followup"},
                                                      reader({"gs-followup": "open"})), True)
amend = [("modified", ".prd-os/issues/gs-x.md")]
check("a .prd-os-only PR amending an open spec merges",
      g.verdict(pr(branch="docs/amend", title="amend"), amend, {"gs-x"}, reader({"gs-x": "open"})), "")
check("a removed spec is not judged",
      g.verdict(pr(branch="feat/y", title="y"), [("removed", ".prd-os/issues/gs-x.md")], {"gs-x"},
                reader({"gs-x": "in-progress"})), "")
body395 = "H5 `gs-runtime-checkout` of prd-gs-health (track H). Depends on gs-done. Follow-up: gs-later."
st = {"gs-runtime-checkout": "in-progress", "gs-done": "closed", "gs-later": "open"}
why = g.verdict(pr(branch="feat/y", title="y", body=body395), CODE, set(st), reader(st))
check("a body naming an in-progress spec is refused (the #395 body)", "gs-runtime-checkout.md" in why, True)
check("... while the closed dependency and the open follow-up it cites are not",
      ("gs-done" in why, "gs-later" in why), (False, False))
check("an id is matched as a whole token, never inside a longer id",
      g.verdict(pr(branch="gs/gs-runtime-checkout-closeout", title="y"), CODE, {"gs-runtime-checkout"},
                reader({"gs-runtime-checkout": "in-progress"})), "")
check("the worker's lowercased branch names an uppercase spec id (linear-worker.sh BRANCH=sana/<lowercased>)",
      "ASK-1810.md reads status: in-progress" in g.verdict(pr(branch="sana/ask-1810", title="worker run: the thing"),
                                                           CODE, {"ASK-1810"}, reader({"ASK-1810": "in-progress"})), True)
check("a PR naming no spec merges",
      g.verdict(pr(branch="feat/y", title="y"), CODE, {"gs-x"}, reader({"gs-x": "in-progress"})), "")
check("spec_status reads frontmatter only",
      (g.spec_status("---\nid: x\nstatus: closed\n---\nstatus: open\n"), g.spec_status("status: closed\n"),
       g.spec_status("---\nid: x\n---\nstatus: closed\n")), ("closed", "", ""))

print("-- the run step (ASK-4947, reopened)")
closes = CODE + [("modified", ".prd-os/issues/gs-x.md")]
closed_x = reader({"gs-x": "closed", "gs-y": "closed"})
check("a closed spec whose run nobody named is refused",
      "gs-x.md reads closed, but it has a run_step" in g.verdict(pr(branch="feat/y", title="y"), closes, {"gs-x"},
                                                                 closed_x, lambda sid: True), True)
check("a closed spec whose receipt names the run merges",
      g.verdict(pr(branch="feat/y", title="y"), closes, {"gs-x"}, closed_x, lambda sid: False), "")
check("an in-progress spec is refused, whatever its receipt says",
      "reads status: in-progress" in g.verdict(pr(branch="feat/y", title="y"), closes, {"gs-x"},
                                               reader({"gs-x": "in-progress"}), lambda sid: False), True)
check("a closed spec the title names and this PR does not touch is not asked",
      g.verdict(pr(branch="feat/y", title="gs-y again"), CODE, {"gs-y"}, closed_x, lambda sid: True), "")
row = {"issue_id": "gs-x", "closed_at": "2026-12-24T04:00:00Z"}
later = {**row, "closed_at": "2026-12-24T05:00:00Z"}
back = {"issue_id": "gs-x", "reopened_at": "2026-12-24T04:30:00Z", "reopened_from": "a" * 40}
pend = {**row, "after_the_merge": "pending"}
check("a reopen takes the close before it back, and a newer close stands again",
      [g.run_said(r, "gs-x") for r in ([pend, back], [back, pend], [pend, {**back, "reopened_at": row["closed_at"]}],
                                       [back], [pend, back, {**later, "after_the_merge": "pending"}],
                                       [pend, {**back, "issue_id": "gs-y"}])],
      [False, False, False, False, True, True])
check("run_said reads the newest close row of that spec only",
      [g.run_said(r, "gs-x") for r in (
          [], [row], [{**row, "after_the_merge": "pending"}], [{**row, "ran_evidence": {"exit_code": 0}}],
          [{**row, "after_the_merge": "done"}], [{**row, "issue_id": "gs-y", "after_the_merge": "pending"}],
          [{**row, "after_the_merge": "pending"}, later], [{**later, "after_the_merge": "pending"}, row])],
      [False, False, True, True, False, False, False, True])
check("has_run_step reads frontmatter only",
      [g.has_run_step(t) for t in ("---\nrun_step: \"x\"\n---\n", "---\nid: x\n---\nrun_step: x\n",
                                   "---\nrun_step: \"\"\n---\n", "")], [True, False, False, False])

# ---------------------------------------------------------------- fake gh
tmp = Path(tempfile.mkdtemp(prefix="spec-gate-test-"))
bindir = tmp / "bin"
bindir.mkdir()
state = tmp / "state.json"
calls = tmp / "gh.calls"
(bindir / "gh").write_text(f"""#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
open({str(calls)!r}, "a").write(" ".join(args) + "\\n")
st = json.load(open({str(state)!r}))
joined = " ".join(args)
if st.get("reads502") and args[:2] != ["pr", "merge"] and "autoMergeRequest" not in joined:
    print("gh: Something went wrong (HTTP 502)", file=sys.stderr); sys.exit(1)
if args[:2] == ["pr", "view"] and "autoMergeRequest" in joined:
    print("true" if st.get("armed") else "false"); sys.exit(0)
if args[:2] == ["pr", "view"]:
    print(json.dumps({{"number": 395, "headRefOid": "a75249aa0000", "headRefName": st["branch"],
                      "title": "t", "body": "", "changedFiles": len(st["files"])}})); sys.exit(0)
if args[:2] == ["pr", "merge"]:
    st["armed"] = "--disable-auto" not in args
    json.dump(st, open({str(state)!r}, "w")); sys.exit(0)
if args[0] == "api" and "/files" in joined:
    page = int(joined.split("&page=")[1].split()[0])
    for s, f in st["files"][100 * page - 100:100 * page]: print(s + "\\t" + f)
    sys.exit(0)
if args[0] == "api" and "contents/.prd-os/issues?" in joined:
    for k in st["specs"]: print(k + ".md")
    sys.exit(0)
if args[0] == "api" and "contents/.prd-os/issues/" in joined:
    sid = joined.split("contents/.prd-os/issues/")[1].split(".md")[0]
    if "?ref=main" in joined and "base" in st:
        print("---\\nid: " + sid + "\\nstatus: " + st["base"] + "\\n---"); sys.exit(0)
    if sid not in st["specs"]:
        print("HTTP 404: Not Found", file=sys.stderr); sys.exit(1)
    step = "run_step: " + json.dumps(st["run_step"]) + "\\n" if st.get("run_step") else ""
    print("---\\nid: " + sid + "\\nstatus: " + st["specs"][sid] + "\\n" + step + "---\\n"); sys.exit(0)
if args[0] == "api" and "contents/.prd-os/receipts.d/" in joined:
    print(json.dumps(st["receipts"][joined.split("/contents/")[1].split("?")[0]])); sys.exit(0)
print("fake gh: unhandled " + joined, file=sys.stderr); sys.exit(1)
""")
(bindir / "gh").chmod(0o755)
env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}")
for k in ("GH_REPO", "GH_HOST", "GH_TOKEN"):
    env.pop(k, None)
repo = tmp / "repo"
(repo / ".prd-os" / "issues").mkdir(parents=True)
nospec = tmp / "nospec"
nospec.mkdir()


def setup(spec_status, armed=False, reads502=False):
    state.write_text(json.dumps({"branch": "gs/gs-runtime-checkout", "armed": armed, "files": CODE,
                                 "specs": {"gs-runtime-checkout": spec_status}, "reads502": reads502}))
    calls.write_text("")


def setup_run(status, receipt=None, base="in-progress"):
    """A PR that changes a spec with a run step and adds one close receipt, or none."""
    path = ".prd-os/receipts.d/20261224T040000000000Z-receipt-0123456789abcdef.jsonl"
    setup(status)
    st = json.loads(state.read_text())
    st.update(run_step="gh run list --limit 1", base=base, receipts={path: receipt} if receipt else {})
    st["files"] = CODE + [["modified", ".prd-os/issues/gs-runtime-checkout.md"]] + [["added", p] for p in st["receipts"]]
    state.write_text(json.dumps(st))


def cli(n="395", *more):
    p = subprocess.run([sys.executable, str(GATE), n, "--dir", str(repo), *more], capture_output=True, text=True, env=env)
    return p.returncode, p.stdout.strip()


print("-- the CLI against a fake gh")
setup("in-progress")
rc, out = cli()
check("in-progress spec -> exit 2 with the refusal line", (rc, "gs-runtime-checkout.md reads status: in-progress" in out),
      (2, True))
setup("closed")
check("closed spec -> exit 0, silent", cli(), (0, ""))
check("a PR URL is accepted (lessons-daily.sh holds one)", cli("https://github.com/o/r/pull/395"), (0, ""))
CLOSE = {"issue_id": "gs-runtime-checkout", "closed_at": "2026-12-24T04:00:00Z"}
PEND = {**CLOSE, "after_the_merge": "pending"}
for label, args, want in (
        ("a closed spec with a run step and a pending receipt -> exit 0", ("closed", PEND), 0),
        ("... with a receipt that says it ran -> exit 0", ("closed", {**CLOSE, "ran_evidence": {"exit_code": 0}}), 0),
        ("... with a receipt silent on the run -> exit 2", ("closed", CLOSE), 2),
        ("... with `closed` typed in and no receipt -> exit 2", ("closed", None), 2),
        ("... already closed on the base, only edited here -> exit 0", ("closed", None, "closed"), 0),
        ("... closed again here with a silent receipt -> exit 2", ("closed", CLOSE, "closed"), 2),
        ("... reopened here and closed by hand -> exit 2",
         ("closed", {"issue_id": "gs-runtime-checkout", "reopened_at": "2026-12-24T04:00:00Z"}, "closed"), 2),
        ("PR 1550's shape, in-progress with a pending receipt -> exit 2", ("in-progress", PEND), 2)):
    setup_run(*args)
    check(label, cli()[0], want)
print("-- the verify job: red only when auto-merge is on and the order is open")
for label, spec_now, armed, down, want, words in (
        ("armed and open", "in-progress", "true", False, 1, ("NOT A TEST FAILURE", "#395", "gs-runtime-checkout", "push")),
        ("armed and closed", "closed", "true", False, 0, ("no open work order",)),
        ("not armed and open", "in-progress", "false", False, 0, ("auto-merge is off", "gs-runtime-checkout")),
        ("GitHub not readable", "in-progress", "true", True, 0, ("not checked", "COULD NOT TELL"))):
    setup(spec_now, reads502=down)
    rc, out = cli("395", "--ci-armed", armed)
    check(f"{label} -> exit {want}", (rc, [w for w in words if w not in out]), (want, []))
# ASK-4947: one call after the other outran the merge hook's 4 s, and five real PRs went through.
# Each pair below must be in flight together: a call that waits alone says so.
pairs = {"view": threading.Barrier(2), "text": threading.Barrier(2)}
alone, seen, real_gh = [], [], g.gh


def paired_gh(args, cwd, until=None):
    seen.append(tuple(args))
    joined = " ".join(args)
    kind = "view" if args[1] == "view" or "/files" in joined else "text" if "contents/.prd-os/issues/" in joined else ""
    if kind:
        try:
            pairs[kind].wait(timeout=10)
        except threading.BrokenBarrierError:
            alone.append(joined[:60])
    p = subprocess.run([str(bindir / "gh")] + args, capture_output=True, text=True, env=env, cwd=cwd)
    if p.returncode:
        raise FileNotFoundError(p.stderr)
    return p.stdout


setup_run("in-progress", PEND)
g.gh = paired_gh
try:
    rc, _ = g.check("395", str(repo))
finally:
    g.gh = real_gh
check("the view and the files, then the order at both ends, are asked side by side and once",
      (rc, alone, len(seen) - len(set(seen))), (2, [], 0))

print("-- a PR of 350 files, its order on the last page (sync PRs of 1302 and 2519 files, 2026-12-31)")
setup("in-progress")
st = json.loads(state.read_text())
st["files"] = [["added", f"q-system/f{i}.md"] for i in range(349)] + [["modified", ".prd-os/issues/gs-runtime-checkout.md"]]
state.write_text(json.dumps(st))
late, apart = threading.Barrier(3), []


def paged_gh(args, cwd, until=None):
    page = " ".join(args).partition("&page=")[2].split(" ")[0]
    if page in ("2", "3", "4"):
        try:
            late.wait(timeout=10)
        except threading.BrokenBarrierError:
            apart.append(page)
    return subprocess.run([str(bindir / "gh")] + args, capture_output=True, text=True, env=env, cwd=cwd).stdout


g.gh = paged_gh
try:
    rc, said = g.check("395", str(repo))
finally:
    g.gh = real_gh
asked_pages = calls.read_text().count("/files?")
check("pages 2 to 4 are asked side by side, each page once", (apart, asked_pages), ([], 4))
check("... and the order on page 4 holds the merge", (rc, "reads status: in-progress" in said), (2, True))
calls.write_text("")
p = subprocess.run([sys.executable, str(GATE), "395", "--dir", str(nospec)], capture_output=True, text=True, env=env)
check("a checkout with no .prd-os/issues is allowed with no gh call",
      (p.returncode, calls.read_text()), (0, ""))
state.write_text(json.dumps({"broken": True}))
rc, out = cli()
check("a gh read that fails is exit 3, never an allow", (rc, "COULD NOT TELL" in out), (3, True))


def arm():
    script = f'. "{LIB}"; automerge_arm 395 "{repo}"; echo "$AUTOMERGE_ARM_STATE|${{AUTOMERGE_ARM_HELD:-}}|$AUTOMERGE_ARM_ERR"'
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
    return p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr


def arms():
    return calls.read_text().count("pr merge --auto --squash 395")


print("-- automerge_arm (linear-worker.sh, converge.sh) asks the gate first")
setup("in-progress")
state_out = arm()
check("in-progress spec -> unarmed, with the gate's line as the error",
      (state_out.split("|")[0], "gs-runtime-checkout.md reads status: in-progress" in state_out), ("unarmed", True))
check("... and gh pr merge --auto was never sent", arms(), 0)
setup("in-progress", armed=True)
state_out = arm()
check("an arm set by someone else is taken back off", (state_out.split("|")[0], "--disable-auto" in calls.read_text()),
      ("unarmed", True))
setup("closed")
check("closed spec -> armed by this call", (arm().split("|")[0], arms()), ("armed", 1))
setup("in-progress")
check("a refusal is marked HELD, so callers can tell it from a gh refusal", arm().split("|")[1], "1")
# PR #816 review finding 1: exit 3 (a gh read failed) took a correct arm back off.
setup("closed", armed=True, reads502=True)
out = arm()
check("a gh read failure (exit 3) never removes an arm: no --disable-auto, state not unarmed, not HELD",
      ("--disable-auto" in calls.read_text(), out.split("|")[0] == "unarmed", out.split("|")[1]), (False, False, ""))
check("... and it never arms either", arms(), 0)

# PR #816 review round 2: python3 exits 2 for a gate it cannot open, and that read
# as a quiet hold. A gate that cannot run is "could not tell", never HELD.
setup("closed")
lib_copy = tmp / "libcopy"
lib_copy.mkdir()
(lib_copy / "pr-verdict-lib.sh").write_text(LIB.read_text())
for f in ("repo-slug-lib.sh",):
    if (SCRIPTS / f).exists():
        (lib_copy / f).write_text((SCRIPTS / f).read_text())
p2 = subprocess.run(["bash", "-c", f'. "{lib_copy}/pr-verdict-lib.sh"; automerge_arm 395 "{repo}"; '
                     f'echo "$AUTOMERGE_ARM_STATE|${{AUTOMERGE_ARM_HELD:-}}|$AUTOMERGE_ARM_ERR"'],
                    capture_output=True, text=True, env=env)
out = (p2.stdout.strip().splitlines() or [""])[-1]
check("a gate that cannot run (python exit 2, no REFUSED line) is never HELD and never disarms",
      (out.split("|")[1] if "|" in out else out, "--disable-auto" in calls.read_text()), ("", False))

# ---------------------------------------------------------------- the worker's words
# PR #816 review finding 2: linear-worker.sh's arm_automerge paged a spec hold as
# "sits there forever. Needs a human: gh pr merge --auto --squash N", which is false
# (pr-owner.py re-asks hourly) and names the merge the gate just refused.
WORKER = SCRIPTS / "linear-worker.sh"
src = WORKER.read_text().splitlines()
start = next(i for i, l in enumerate(src) if l.startswith("arm_automerge() {"))
end = next(i for i in range(start, len(src)) if src[i] == "}")
fn = tmp / "arm_automerge.sh"
fn.write_text("\n".join(src[start:end + 1]) + "\n")
pages = tmp / "pages"
notify = tmp / "notify.sh"
notify.write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "{pages}"\n')
notify.chmod(0o755)


def worker_arm():
    pages.write_text("")
    script = (f'. "{LIB}"; say() {{ printf "LOG: %s\\n" "$*"; }}; page_once() {{ return 0; }}; '
              f'clear_automerge_pages() {{ :; }}; record_automerge() {{ :; }}; artifact_key() {{ echo k; }}; '
              f'NOTIFY="{notify}"; LOG=/dev/null; ISSUE=ASK-9999; REVIEWS_DIR="{tmp}"; TARGET_SLUG=s; '
              f'. "{fn}"; arm_automerge 395 "{repo}"; echo "STATE=$AUTOMERGE"')
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
    return p.stdout + p.stderr, pages.read_text()


print("-- linear-worker.sh arm_automerge reports a spec hold as a hold")
setup("in-progress")
log, paged = worker_arm()
check("the worker extracted and ran (sanity)", "STATE=unarmed" in log, True)
check("a spec hold names the spec in the log", "gs-runtime-checkout.md reads status: in-progress" in log, True)
check("... never tells anyone to run the merge the gate refused", "gh pr merge --auto" in log + paged, False)
check("... never says it sits forever", "forever" in log + paged, False)
check("... and pages nobody: closeout is the expected next step", paged, "")

print("-- the road judge (ASK-3829): GREEN, or WAITING with a reason, on a real small repository")
hub = tmp / "hub"
MANIFEST, OWN = "plugins/p/.claude-plugin/plugin.json", ".prd-os/issues/ASK-1-x.md"
A = "".join(f"{n}\n" for n in range(1, 40))
TIMES = {k: "2026-12-28T01:00:00Z" for k in ("verified_at", "reviewed_at", "findings_triaged_at")}
posted: list = []
open_prs: list = []   # what GitHub lists: number, head sha, base branch, default branch


def git(*args):
    p = subprocess.run(["git", "-C", str(hub), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return p.stdout.strip()


def commit(files, *flags):
    for path, text in files.items():
        (hub / path).parent.mkdir(parents=True, exist_ok=True)
        (hub / path).write_text(text)
    git("add", "-A")
    git("commit", "-qm", "c", "--allow-empty", *flags)
    return git("rev-parse", "HEAD")


def order(status="closed", files=("a.py", "plugins/p/x.py")):
    return f"---\nid: ASK-1-x\nstatus: {status}\nallowed_files:\n" + "".join(f"  - {f}\n" for f in files) + "---\n"


def closing(sha, **over):
    row = {"issue_id": "ASK-1-x", "commit_sha": sha, "closed_at": "2026-12-28T04:00:00Z", **TIMES, **over}
    return {OWN: order(), ".prd-os/receipts.d/1-receipt-1.jsonl": json.dumps(row) + "\n"}


def start(code=None):
    """A branch from main with an open order and its code. Returns the commit that a review reads."""
    git("checkout", "-qfB", "pr", "main")
    return commit({OWN: order("in-progress"), **(code or {"a.py": A.replace("\n2\n", "\ntwo\n")})})


def plugin(version, hook="h"):
    return {MANIFEST: f'{{\n  "version": "{version}",\n  "hook": "{hook}"\n}}\n'}


def hub_gh(args, cwd, until=None):
    """The calls the judge may make, answered from `hub` in GitHub's own shapes. Any other one fails."""
    if args[:2] == ["pr", "view"]:
        return json.dumps({"headRefOid": git("rev-parse", "pr")})
    if any(a.startswith("repos/{owner}/{repo}/pulls?state=open") for a in args):
        return "".join("\t".join(row) + "\n" for row in open_prs)
    if "repos/{owner}/{repo}/check-runs" in args or any("/statuses/" in a for a in args):
        posted.append(" ".join(args))
        return "{}"
    if args[-1] == ".id":
        return "1\n"   # one id for both: this is kipi-system, where a copy of itself is no way in
    path = args[-1].removeprefix("repos/{owner}/{repo}/")
    if path.startswith("compare/"):
        one, two = (git("rev-parse", "main" if x == "HEAD" else x) for x in path[8:].split("..."))
        fork = git("merge-base", one, two)
        if not fork:
            raise FileNotFoundError("HTTP 404")
        files = [{"filename": f, "patch": "@@" + git("diff", "--no-renames", fork, two, "--", f).partition("\n@@")[2]}
                 for f in git("diff", "--no-renames", "--name-only", fork, two).splitlines()]
        ahead, behind = (int(git("rev-list", "--count", r)) for r in (f"{one}..{two}", f"{two}..{one}"))
        said = "diverged" if ahead and behind else "ahead" if ahead else "behind" if behind else "identical"
        return json.dumps({"status": said, "ahead_by": ahead, "merge_base_commit": {"sha": fork}, "files": files})
    if path.startswith("git/trees/"):
        rows = [line.split(None, 3) for line in git("ls-tree", "-r", path[10:].split("?")[0]).splitlines()]
        return json.dumps({"truncated": False, "tree": [dict(zip(("mode", "type", "sha", "path"), r)) for r in rows]})
    if path.startswith("git/blobs/"):
        return git("cat-file", "blob", path[10:]) + "\n"
    raise g.CannotTell(f"no such call: {args}")


def road(name, word, *reasons):
    """`word` and every reason have to be in the judge's line, and its exit code has to agree."""
    rc, line = g.road("7", str(tmp))
    says = "GREEN" if word == "GREEN" else "WAITING"
    fits = {"GREEN": 0, "WAITING": 2, "UNREADABLE": 3}[word] == rc and all(w in line for w in (says, *reasons))
    check(name, fits or (rc, line), True)
    posted.clear()
    g.report("7", str(tmp), "kipi/road")   # GitHub counts a commit status there, and not a check run
    said = "".join(posted)
    says = [w in said for w in ("/check-runs", "state=success", "state=pending", f"/statuses/{git('rev-parse', 'pr')} ")]
    # With no head to write on nothing is written, and a required check that is missing holds the merge too.
    wrote = " at : " not in line
    check("    ... and the status kipi/road " + ("lets it merge" if word == "GREEN" else "holds it"),
          (says, len(said.partition("description=")[2]) <= 140),
          ([False, word == "GREEN", word != "GREEN" and wrote, wrote], True))


hub.mkdir()
git("init", "-qb", "main")
commit({"a.py": A, "b.py": "b\n", "plugins/p/x.py": "x\n", **plugin(1), ".prd-os/issues/ASK-0.md": order()})
g.gh, g.PAUSE = hub_gh, 0
try:
    git("checkout", "-qB", "pr", "main")
    commit({"a.py": "new\n"})
    road("a code change with no order waits", "WAITING", "no order")
    commit({".prd-os/issues/ASK-0.md": order() + "note\n"})
    road("... and an order that another PR closed is not its own", "WAITING", "ASK-0")
    c = start()
    road("an open order waits", "WAITING", "ASK-1-x", "in-progress")
    commit({OWN: order()})
    road("`closed` typed by hand, with no receipt, waits", "WAITING", "receipt")
    commit(closing(c))
    road("its own order, closed with its receipt, is GREEN", "GREEN")
    commit({".prd-os/receipts.d/2-receipt-2.jsonl": json.dumps(
        {"issue_id": "ASK-1-x", "reopened_at": "2026-12-28T05:00:00Z", "commit_sha": c}) + "\n"})
    road("... and a reopen after that close takes it back", "WAITING", "receipt")
    commit({**closing(start(), issue_id="ASK-2"), OWN: order().replace("id: ASK-1-x", "id: ASK-2")})
    road("a receipt of another order does not count, whatever id the file gives itself", "WAITING", "receipt")
    for field in TIMES:
        commit(closing(start(), **{field: None}))
        road(f"a receipt without {field} waits", "WAITING", field)
    for label, sha in (("main's own commit", git("rev-parse", "main")), ("an unknown commit", "e" * 40), ("none", "")):
        start()
        commit(closing(sha))
        check(f"a receipt that names {label} is never GREEN", g.road("7", str(tmp))[0] in (2, 3), True)
    commit(closing(start({"a.py": "new\n", "b.py": "new\n"})))
    road("a file outside the order waits", "WAITING", "b.py", "outside")
    commit({**closing(start()), OWN: order(files=("a.py", "b.py"))})
    road("an order whose allowed files changed after the review waits", "WAITING", "allowed")
    commit({**closing(start()), ".prd-os/config.json": "{}\n"})
    road("the settings of PRD OS are not a record", "WAITING", "config.json")

    for label, ran, word in (("the order's own command", "python3 t.py", "GREEN"), ("another command", "sh x", "WAITING")):
        asks = {OWN: order().replace("status:", 'bypass_check: "python3 t.py"\nstatus:')}
        commit({**closing(start({"a.py": "new\n", OWN: asks[OWN].replace("closed", "in-progress")})), **asks,
                ".prd-os/gates.d/1-gate-1.jsonl": json.dumps({"issue_id": "ASK-1-x", "command": ran}) + "\n"})
        road(f"a standing gate that the close adds with {label}", word)

    commit(closing(start()))
    commit({"a.py": "later\n"})
    road("a code commit after the review waits", "WAITING", "a.py", "after")
    commit({"a.py": A})
    road("... also when it takes the reviewed change back out", "WAITING", "a.py", "after")
    commit(closing(start()))
    (hub / "a.py").chmod(0o755)
    commit({})
    road("... and when it only makes the file executable", "WAITING", "a.py", "after")
    commit(closing(start({"a.py": "one\f@@ read\n"})))
    commit({"a.py": "one\f@@ not read\n"})
    road("... and when the new text sits behind a form feed and @@", "WAITING", "a.py", "after")

    commit(closing(start()))
    git("checkout", "-q", "main")
    commit({"a.py": A.replace("30\n", "thirty\n"), "b.py": "main\n"})
    git("checkout", "-q", "pr")
    git("merge", "-q", "--no-edit", "main")
    road("a merge of main into the same file keeps GREEN: the PR's own patch is the same", "GREEN")
    commit({"b.py": "slipped in\n"}, "--amend")
    road("... and a line slipped into that merge waits", "WAITING", "b.py")

    # Lines that all look alike: a line put in at another place gives the same patch but for its @@ line.
    lib, r = Path(g.__file__).with_name("pr-verdict-lib.sh"), lambda at, new="new\n", end="": "x\n" * at + new + "x\n" * (30 - at) + A + end
    git("branch", "-f", "before", "main")
    git("checkout", "-q", "main")
    commit({"r.py": r(0, "")})
    for name, theirs, merged, word in (
            ("main's own lines in the same file", r(0, "", "main\n"), None, "GREEN"),
            ("... and the PR's line moved to a place that looks the same", r(0, "", "main\n"), r(20, end="main\n"), "WAITING"),
            ("... and the PR's line changed", r(0, "", "main\n"), r(10, "other\n", "main\n"), "WAITING"),
            ("... and a line of main's left out", r(0, "", "main\n"), r(10), "WAITING"),
            ("both sides changed one place, and a hand chose", r(10, "main\n"), r(10), "WAITING"),
            ("no merge: a later commit moves the line", None, r(20), "WAITING")):
        git("branch", "-f", "then", "main")
        allowed = {OWN: order(files=("r.py",))}
        closed = commit({**closing(start({"r.py": r(10), OWN: allowed[OWN].replace("closed", "in-progress")})), **allowed})
        if theirs:
            git("checkout", "-q", "main")
            commit({"r.py": theirs})
            git("checkout", "-q", "pr")
            git("merge", "-q", "--no-edit", "main")
        if merged:
            commit({"r.py": merged}, *(["--amend"] if theirs and word != "GREEN" and not git("ls-files", "-u") else []))
        road(f"main comes in with {name}", word, *(["r.py changed after the review"] if word == "WAITING" else []))
        same = subprocess.run(["bash", "-c", f'. "{lib}"; approval_carry_paths "$@"', "-", str(hub), "main", closed,
                               git("rev-parse", "pr")], capture_output=True, text=True).stdout.strip()
        check("    and pr-verdict-lib.sh, which keeps an approval, says the same", same.split(":")[0],
              {"GREEN": "carry", "WAITING": "no"}[word])
        git("checkout", "-qf", "main")
        git("reset", "-q", "--keep", "then")
    git("reset", "-q", "--keep", "before")

    commit(closing(start({"plugins/p/x.py": "new\n", **plugin(2)})))
    road("a version number rides along with its plugin", "GREEN")
    commit(plugin(3))
    road("... also when it moves after the review", "GREEN")
    commit(plugin(3, "other"))
    road("... and nothing else in that file does", "WAITING", MANIFEST)

    git("checkout", "-qfB", "pr", "main")
    commit({".prd-os/issues/ASK-9.md": order("open"), ".prd-os/prds/p.md": "p\n"})
    road("records only is GREEN: a split brings open orders and no code", "GREEN", "records only")
    git("branch", "-f", "before", "main")
    git("checkout", "-q", "main")
    git("merge", "-q", "--no-ff", "--no-edit", "pr")
    road("a PR with no change against main is WAITING: there is nothing to judge", "WAITING", "no change")
    check("... and asked against main as it was before that merge, it is judged",
          g.road("7", str(tmp), git("rev-parse", "main^1"))[0], 0)
    git("reset", "-q", "--keep", "before")

    c = start()
    check("the report of a waiting PR is neutral, which no script of ours reads as running or red",
          (g.main(["7", "--road", "--post", "kipi/road-report"]),
           [w in posted[-1] for w in ("conclusion=neutral", "name=kipi/road-report", c)]), (0, [True] * 3))
    commit(closing(c))
    g.main(["7", "--road", "--post", "kipi/road-report"])
    check("... and of a GREEN one is success", "conclusion=success" in posted[-1], True)

    done, head = ["--road", "--post", "kipi/road-report", "--run-head"], git("rev-parse", "pr")
    open_prs[:] = [("6", "f" * 40, "main", "main"), ("7", head, "main", "main"), ("8", head, "side", "main")]
    posted.clear()
    check("verify ended on a commit: the open PR into main with that head is judged, from a fork or not",
          (g.main([*done, head]), len(posted), f"head_sha={head}" in "".join(posted)), (0, 1, True))
    posted.clear()
    check("... a commit that is no open PR's head any more gets no answer", (g.main([*done, c]), posted), (0, []))
    open_prs[:] = [("7", c, "main", "main")]
    check("... nor does the old or the new head when a push lands while the judge reads",
          (g.main([*done, c]), posted), (0, []))
    check("... and a head that is no commit id asks GitHub nothing", (g.main([*done, "$(id)"]), posted), (0, []))
    open_prs[:] = [("7", head, "main", "main")]
    heads = iter([head, c])
    g.gh = lambda args, cwd, until=None: (json.dumps({"headRefOid": next(heads)}) if args[:2] == ["pr", "view"]
                                          else hub_gh(args, cwd))
    check("... also when the push lands after the judge read the head", (g.main([*done, head]), posted), (0, []))
    for what, call in (("list", "pulls?state=open"), ("answer to be read", "compare/"), ("write", "/check-runs")):
        for times, want in ((2, (0, 1)), (99, (75, 0))):
            left = [times]

            def flaky(args, cwd, until=None):
                if left[0] and any(call in a for a in args):
                    left[0] -= 1
                    raise g.CannotTell("HTTP 503")
                return hub_gh(args, cwd)
            g.gh = flaky
            posted.clear()
            rc = g.main([*done, head])
            said = [p for p in posted if "conclusion=success" in p]
            check(f"GitHub fails {times} times at the {what}: asked again, and in the end exit 75, not 0",
                  (rc, len(said)), want)
    g.gh = hub_gh
    g.gh = lambda args, cwd, until=None: hub_gh(args, cwd).replace('"truncated": false', '"truncated": true')
    road("a list of files that GitHub cut short is WAITING", "UNREADABLE")

    for fault in (g.CannotTell("down"), IndexError("down")):
        def down(args, cwd, until=None):
            raise fault
        g.gh = down
        road(f"... and so is a judge that stops on {type(fault).__name__}", "UNREADABLE", "down")

    def silent(args, cwd, until=None):
        raise g.CannotTell("HTTP 503")
    g.gh = silent
    check("--post by PR number, and GitHub gives no answer: exit 75, not 0",
          g.main(["7", "--road", "--post", "kipi/road-report"]), 75)
    g.gh = lambda args, cwd, until=None: (silent if any("/check-runs" in a for a in args) else hub_gh)(args, cwd)
    check("... also when only the write of the answer fails",
          g.main(["7", "--road", "--post", "kipi/road-report"]), 75)
finally:
    g.gh = real_gh

# This test goes to every instance, road.yml does not: only the skeleton has the registry.
if (SCRIPTS.parents[2] / "instance-registry.json").is_file():
    flow = SCRIPTS.parents[2] / ".github/workflows/road.yml"
    said = flow.read_text() if flow.is_file() else ""
    check("road.yml runs main's judge when verify ends on a PR, and never fetches the PR's code",
          ([w in said for w in ("github.event.workflow_run.name == 'verify'", 'road-repair.py --run-head "$HEAD_SHA"',
                                "github.event.workflow_run.event == 'pull_request'", "contents: read",
                                "HEAD_SHA: ${{ matrix.head }}", "continue-on-error: true",
                                "inputs.what == 'ask-open'", "road-repair.py --heads", "  checks: write\n", "  statuses: write\n")],
           [w for w in ("pull_request_target:", "head_branch", "head_ref", "refs/pull", "display_title", "artifact",
                        "contents: write") if w in said], said.count("head_sha")), ([True] * 10, [], 1))
    check("... and it cancels no run, because a cancelled job reads as red CI", "cancel-in-progress" in said, False)

print("-- this file's own last lines, read by the runner")
runner = runpy.run_path(str(SCRIPTS / "../../../plugins/kipi-dsse/scripts/issue_runner.py"))
for name, fails, want in (("a red run shows its count and its failed case", ["one case"], ((3, 0), {f"{Path(__file__).name}::one_case"})),
                          ("a green run shows its count and no failed case", [], ((2, 0), set()))):
    said = ending(fails, ["a", "b"], 1.0)
    check(name, (runner["_count_ran"](said, ""), runner["_failing_tests"](said, "")), want)

print()
# CI's re-verify of a closed order reads this shape and refuses a test that prints no count.
print(ending(FAILS, PASSED, time.perf_counter() - BEGAN))
sys.exit(1 if FAILS else 0)
